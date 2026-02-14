# contracts/rosca_contract.py
from pyteal import *

def approval_program():
    """
    ROSCA Smart Contract - Approval Program
    Handles rotating savings circle with weekly deposits and payouts
    """
    
    # Global state keys
    key_circle_active = Bytes("circle_active")
    key_current_round = Bytes("current_round")
    key_weekly_amount = Bytes("weekly_amount")
    key_total_members = Bytes("total_members")
    key_round_start_time = Bytes("round_start_time")
    key_week_duration = Bytes("week_duration")
    key_creator = Bytes("creator")
    
    # Local state keys (per member)
    key_is_member = Bytes("is_member")
    key_member_index = Bytes("member_index")
    key_paid_this_round = Bytes("paid_this_round")
    key_is_defaulter = Bytes("is_defaulter")
    key_total_paid = Bytes("total_paid")
    key_has_received = Bytes("has_received")
    
    # Method selectors
    on_creation = Txn.application_id() == Int(0)
    on_opt_in = Txn.on_completion() == OnComplete.OptIn
    on_close_out = Txn.on_completion() == OnComplete.CloseOut
    on_update = Txn.on_completion() == OnComplete.UpdateApplication
    on_delete = Txn.on_completion() == OnComplete.DeleteApplication
    
    # Subroutines
    @Subroutine(TealType.uint64)
    def is_creator():
        return Txn.sender() == App.globalGet(key_creator)
    
    @Subroutine(TealType.uint64)
    def is_member(account: Expr):
        return App.localGet(account, key_is_member)
    
    # Initialize the contract
    handle_creation = Seq([
        App.globalPut(key_circle_active, Int(0)),
        App.globalPut(key_current_round, Int(0)),
        App.globalPut(key_weekly_amount, Btoi(Txn.application_args[0])),  # Weekly amount
        App.globalPut(key_total_members, Int(0)),
        App.globalPut(key_week_duration, Int(604800)),  # 7 days in seconds
        App.globalPut(key_round_start_time, Int(0)),
        App.globalPut(key_creator, Txn.sender()),
        Approve()
    ])
    
    # Member joins the circle
    handle_opt_in = Seq([
        Assert(App.globalGet(key_circle_active) == Int(0)),  # Can only join before circle starts
        Assert(App.globalGet(key_total_members) < Int(20)),  # Max 20 members
        
        App.localPut(Txn.sender(), key_is_member, Int(1)),
        App.localPut(Txn.sender(), key_member_index, App.globalGet(key_total_members)),
        App.localPut(Txn.sender(), key_paid_this_round, Int(0)),
        App.localPut(Txn.sender(), key_is_defaulter, Int(0)),
        App.localPut(Txn.sender(), key_total_paid, Int(0)),
        App.localPut(Txn.sender(), key_has_received, Int(0)),
        
        App.globalPut(key_total_members, App.globalGet(key_total_members) + Int(1)),
        Approve()
    ])
    
    # Start the circle (creator only)
    start_circle = Seq([
        Assert(is_creator()),
        Assert(App.globalGet(key_circle_active) == Int(0)),
        Assert(App.globalGet(key_total_members) >= Int(3)),  # Minimum 3 members
        
        App.globalPut(key_circle_active, Int(1)),
        App.globalPut(key_current_round, Int(0)),
        App.globalPut(key_round_start_time, Global.latest_timestamp()),
        Approve()
    ])
    
    # Make weekly payment
    make_payment = Seq([
        Assert(App.globalGet(key_circle_active) == Int(1)),
        Assert(is_member(Txn.sender())),
        Assert(App.localGet(Txn.sender(), key_is_defaulter) == Int(0)),
        Assert(App.localGet(Txn.sender(), key_paid_this_round) == Int(0)),
        
        # Verify payment transaction
        Assert(Gtxn[Txn.group_index() - Int(1)].type_enum() == TxnType.Payment),
        Assert(Gtxn[Txn.group_index() - Int(1)].receiver() == Global.current_application_address()),
        Assert(Gtxn[Txn.group_index() - Int(1)].amount() == App.globalGet(key_weekly_amount)),
        Assert(Gtxn[Txn.group_index() - Int(1)].sender() == Txn.sender()),
        
        # Mark as paid
        App.localPut(Txn.sender(), key_paid_this_round, Int(1)),
        App.localPut(Txn.sender(), key_total_paid, 
                     App.localGet(Txn.sender(), key_total_paid) + App.globalGet(key_weekly_amount)),
        Approve()
    ])
    
    # Distribute pooled funds
    distribute_payout = Seq([
        Assert(App.globalGet(key_circle_active) == Int(1)),
        Assert(is_creator()),
        
        # Send payout via inner transaction
        InnerTxnBuilder.Begin(),
        InnerTxnBuilder.SetFields({
            TxnField.type_enum: TxnType.Payment,
            TxnField.receiver: Txn.accounts[1],  # Receiver passed as account argument
            TxnField.amount: App.globalGet(key_weekly_amount) * App.globalGet(key_total_members),
            TxnField.fee: Int(1000)  # Minimum fee for inner tx
        }),
        InnerTxnBuilder.Submit(),
        
        Approve()
    ])
    
    # Advance to next round
    advance_round = Seq([
        Assert(is_creator()),
        
        App.globalPut(key_current_round, App.globalGet(key_current_round) + Int(1)),
        App.globalPut(key_round_start_time, Global.latest_timestamp()),
        
        Approve()
    ])
    
    # Mark member as defaulter
    mark_defaulter = Seq([
        Assert(is_creator()),
        Assert(App.globalGet(key_circle_active) == Int(1)),
        
        App.localPut(Txn.accounts[1], key_is_defaulter, Int(1)),
        App.globalPut(key_circle_active, Int(2)),  # Freeze circle
        Approve()
    ])
    
    # Request refund
    request_refund = Seq([
        Assert(App.globalGet(key_circle_active) == Int(2)),  # Circle must be frozen
        Assert(is_member(Txn.sender())),
        Assert(App.localGet(Txn.sender(), key_has_received) == Int(0)),
        Assert(App.localGet(Txn.sender(), key_total_paid) > Int(0)),
        
        # Refund member's contributions
        InnerTxnBuilder.Begin(),
        InnerTxnBuilder.SetFields({
            TxnField.type_enum: TxnType.Payment,
            TxnField.receiver: Txn.sender(),
            TxnField.amount: App.localGet(Txn.sender(), key_total_paid),
            TxnField.fee: Int(1000)  # Minimum fee for inner tx
        }),
        InnerTxnBuilder.Submit(),
        
        App.localPut(Txn.sender(), key_total_paid, Int(0)),
        Approve()
    ])
    
    # Route application calls
    handle_noop = Cond(
        [Txn.application_args[0] == Bytes("start_circle"), start_circle],
        [Txn.application_args[0] == Bytes("make_payment"), make_payment],
        [Txn.application_args[0] == Bytes("distribute_payout"), distribute_payout],
        [Txn.application_args[0] == Bytes("advance_round"), advance_round],
        [Txn.application_args[0] == Bytes("mark_defaulter"), mark_defaulter],
        [Txn.application_args[0] == Bytes("request_refund"), request_refund]
    )
    
    # Main program logic - THIS IS THE "program" VARIABLE!
    program = Cond(
        [on_creation, handle_creation],
        [on_opt_in, handle_opt_in],
        [on_close_out, Reject()],
        [on_update, Return(is_creator())],
        [on_delete, Return(is_creator())],
        [Txn.on_completion() == OnComplete.NoOp, handle_noop]
    )
    
    # Return the program
    return program


def clear_state_program():
    """
    Clear state program - called when account clears local state
    """
    return Approve()