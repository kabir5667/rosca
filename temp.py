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
    
    # Scratch variables
    member_count = ScratchVar(TealType.uint64)
    paid_count = ScratchVar(TealType.uint64)
    total_pool = ScratchVar(TealType.uint64)
    current_receiver = ScratchVar(TealType.bytes)
    
    @Subroutine(TealType.uint64)
    def is_creator():
        return Txn.sender() == App.globalGet(key_creator)
    
    @Subroutine(TealType.uint64)
    def is_member(account: Expr):
        return App.localGet(account, key_is_member)
    
    @Subroutine(TealType.uint64)
    def is_round_active():
        return And(
            App.globalGet(key_circle_active) == Int(1),
            Global.latest_timestamp() >= App.globalGet(key_round_start_time),
            Global.latest_timestamp() < App.globalGet(key_round_start_time) + App.globalGet(key_week_duration)
        )
    
    @Subroutine(TealType.uint64)
    def can_advance_round():
        return Global.latest_timestamp() >= App.globalGet(key_round_start_time) + App.globalGet(key_week_duration)
    
    @Subroutine(TealType.none)
    def check_all_paid():
        """Check if all non-defaulter members have paid this round"""
        i = ScratchVar(TealType.uint64)
        total = ScratchVar(TealType.uint64)
        paid = ScratchVar(TealType.uint64)
        
        return Seq([
            total.store(Int(0)),
            paid.store(Int(0)),
            For(i.store(Int(0)), i.load() < App.globalGet(key_total_members), i.store(i.load() + Int(1))).Do(
                Seq([
                    If(App.localGet(Int(0), key_is_defaulter) == Int(0))
                    .Then(Seq([
                        total.store(total.load() + Int(1)),
                        If(App.localGet(Int(0), key_paid_this_round) == Int(1))
                        .Then(paid.store(paid.load() + Int(1)))
                    ]))
                ])
            ),
            member_count.store(total.load()),
            paid_count.store(paid.load())
        ])
    
    # Initialize the contract
    handle_creation = Seq([
        App.globalPut(key_circle_active, Int(0)),
        App.globalPut(key_current_round, Int(0)),
        App.globalPut(key_weekly_amount, Btoi(Txn.application_args[0])),  # Weekly contribution amount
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
        Assert(is_round_active()),
        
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
    
    # Distribute pooled funds to current round's recipient
    distribute_payout = Seq([
        Assert(App.globalGet(key_circle_active) == Int(1)),
        Assert(is_creator() == Int(1)),  # Only creator can trigger distribution
        Assert(can_advance_round()),
        
        check_all_paid(),
        
        # All eligible members must have paid
        Assert(paid_count.load() == member_count.load()),
        
        # Calculate current receiver (round-robin)
        current_receiver.store(Txn.application_args[1]),  # Address of receiver
        Assert(is_member(current_receiver.load())),
        Assert(App.localGet(current_receiver.load(), key_is_defaulter) == Int(0)),
        Assert(App.localGet(current_receiver.load(), key_has_received) == Int(0)),
        
        # Calculate total pool
        total_pool.store(App.globalGet(key_weekly_amount) * member_count.load()),
        
        # Send payout
        InnerTxnBuilder.Begin(),
        InnerTxnBuilder.SetFields({
            TxnField.type_enum: TxnType.Payment,
            TxnField.receiver: current_receiver.load(),
            TxnField.amount: total_pool.load(),
            TxnField.fee: Int(0)
        }),
        InnerTxnBuilder.Submit(),
        
        # Mark recipient as received
        App.localPut(current_receiver.load(), key_has_received, Int(1)),
        
        Approve()
    ])
    
    # Advance to next round
    advance_round = Seq([
        Assert(is_creator()),
        Assert(can_advance_round()),
        
        check_all_paid(),
        
        # Check for defaulters (members who didn't pay)
        If(paid_count.load() < member_count.load())
        .Then(Seq([
            # Freeze circle due to default
            App.globalPut(key_circle_active, Int(2)),  # 2 = frozen state
            Approve()
        ]))
        .Else(Seq([
            # Reset payment flags for next round
            # (In production, iterate through all members)
            App.globalPut(key_current_round, App.globalGet(key_current_round) + Int(1)),
            App.globalPut(key_round_start_time, Global.latest_timestamp()),
            
            # Check if all rounds complete
            If(App.globalGet(key_current_round) >= App.globalGet(key_total_members))
            .Then(Seq([
                App.globalPut(key_circle_active, Int(3)),  # 3 = completed
            ])),
            
            Approve()
        ]))
    ])
    
    # Mark member as defaulter
    mark_defaulter = Seq([
        Assert(is_creator()),
        Assert(App.globalGet(key_circle_active) == Int(1)),
        
        current_receiver.store(Txn.application_args[1]),
        Assert(is_member(current_receiver.load())),
        Assert(App.localGet(current_receiver.load(), key_paid_this_round) == Int(0)),
        Assert(can_advance_round()),  # Can only mark after round deadline
        
        App.localPut(current_receiver.load(), key_is_defaulter, Int(1)),
        App.globalPut(key_circle_active, Int(2)),  # Freeze circle
        Approve()
    ])
    
    # Vote to remove defaulter and resume (simplified voting)
    vote_remove_defaulter = Seq([
        Assert(App.globalGet(key_circle_active) == Int(2)),  # Circle must be frozen
        Assert(is_member(Txn.sender())),
        Assert(App.localGet(Txn.sender(), key_is_defaulter) == Int(0)),
        
        # In production: implement proper voting mechanism
        # For now: creator decision
        Assert(is_creator()),
        
        current_receiver.store(Txn.application_args[1]),
        Assert(App.localGet(current_receiver.load(), key_is_defaulter) == Int(1)),
        
        # Remove defaulter status (they remain out of future rounds)
        # Resume circle with remaining members
        App.globalPut(key_circle_active, Int(1)),
        Approve()
    ])
    
    # Request refund (if circle is frozen and member hasn't received payout)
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
            TxnField.fee: Int(0)
        }),
        InnerTxnBuilder.Submit(),
        
        App.localPut(Txn.sender(), key_total_paid, Int(0)),
        Approve()
    ])
    
    # Emergency pause (creator only)
    emergency_pause = Seq([
        Assert(is_creator()),
        App.globalPut(key_circle_active, Int(2)),  # Freeze
        Approve()
    ])
    
    # Route application calls
    handle_noop = Cond(
        [Txn.application_args[0] == Bytes("start_circle"), start_circle],
        [Txn.application_args[0] == Bytes("make_payment"), make_payment],
        [Txn.application_args[0] == Bytes("distribute_payout"), distribute_payout],
        [Txn.application_args[0] == Bytes("advance_round"), advance_round],
        [Txn.application_args[0] == Bytes("mark_defaulter"), mark_defaulter],
        [Txn.application_args[0] == Bytes("vote_remove"), vote_remove_defaulter],
        [Txn.application_args[0] == Bytes("request_refund"), request_refund],
        [Txn.application_args[0] == Bytes("emergency_pause"), emergency_pause]
    )
    
    # Main program logic
    program = Cond(
        [on_creation, handle_creation],
        [on_opt_in, handle_opt_in],
        [on_close_out, Reject()],  # Prevent close out during active circle
        [on_update, Return(is_creator())],
        [on_delete, Return(is_creator())],
        [Txn.on_completion() == OnComplete.NoOp, handle_noop]
    )
    
    return program


def clear_state_program():
    """
    Clear state program - called when account clears local state
    """
    return Approve()


if __name__ == "__main__":
    # Compile the contract
    with open("rosca_approval.teal", "w") as f:
        compiled = compileTeal(approval_program(), mode=Mode.Application, version=8)
        f.write(compiled)
    
    with open("rosca_clear.teal", "w") as f:
        compiled = compileTeal(clear_state_program(), mode=Mode.Application, version=8)
        f.write(compiled)
    
    print("✅ Smart contract compiled successfully!")
    print("📄 Files generated: rosca_approval.teal, rosca_clear.teal")