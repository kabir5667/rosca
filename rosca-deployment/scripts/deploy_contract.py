from algosdk import account, mnemonic, transaction
from algosdk.v2client import algod
from algosdk.logic import get_application_address
import base64
import sys
import os

# Add project root to path so config can be found
script_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(script_dir)
sys.path.insert(0, project_root)
os.chdir(project_root)  # Ensure contracts/ paths resolve correctly

from config.config import get_algod_client, CREATOR_MNEMONIC, WEEKLY_AMOUNT

def wait_for_confirmation(client, txid):
    """Wait for transaction confirmation"""
    last_round = client.status().get("last-round")
    txinfo = client.pending_transaction_info(txid)
    
    while not (txinfo.get("confirmed-round") and txinfo.get("confirmed-round") > 0):
        print(f"Waiting for confirmation... (current round: {last_round})")
        last_round += 1
        client.status_after_block(last_round)
        txinfo = client.pending_transaction_info(txid)
    
    print(f"Transaction confirmed in round {txinfo.get('confirmed-round')}")
    return txinfo

def compile_program(client, source_code):
    """Compile TEAL source code"""
    compile_response = client.compile(source_code)
    return base64.b64decode(compile_response["result"])

def deploy_contract():
    """Deploy the ROSCA smart contract to TestNet"""
    
    # Initialize client
    client = get_algod_client()
    
    # Get creator account from mnemonic
    creator_private_key = mnemonic.to_private_key(CREATOR_MNEMONIC)
    creator_address = account.address_from_private_key(creator_private_key)
    
    print(f"Deploying from: {creator_address}")
    
    # Check account balance
    account_info = client.account_info(creator_address)
    balance = account_info.get("amount") / 1_000_000
    print(f"Account balance: {balance} ALGO")
    
    if balance < 1:
        print("Insufficient balance! Get TestNet ALGO from:")
        print("   https://testnet.algoexplorer.io/dispenser")
        return
    
    # Read TEAL programs
    with open("contracts/rosca_approval.teal", "r") as f:
        approval_program_teal = f.read()
    
    with open("contracts/rosca_clear.teal", "r") as f:
        clear_program_teal = f.read()
    
    # Compile programs
    print("\nCompiling TEAL programs...")
    approval_program_compiled = compile_program(client, approval_program_teal)
    clear_program_compiled = compile_program(client, clear_program_teal)
    
    # Define schema
    global_schema = transaction.StateSchema(
        num_uints=8,      # circle_active, current_round, weekly_amount, total_members, 
                          # round_start_time, week_duration, creator (as uint), etc.
        num_byte_slices=2  # creator address, any other byte data
    )
    
    local_schema = transaction.StateSchema(
        num_uints=6,      # is_member, member_index, paid_this_round, is_defaulter, 
                          # total_paid, has_received
        num_byte_slices=0
    )
    
    # Get transaction parameters
    params = client.suggested_params()
    
    # Create application transaction
    print("\nCreating application transaction...")
    
    # Application arguments
    app_args = [
        WEEKLY_AMOUNT.to_bytes(8, 'big')  # weekly_amount as first argument
    ]
    
    txn = transaction.ApplicationCreateTxn(
        sender=creator_address,
        sp=params,
        on_complete=transaction.OnComplete.NoOpOC,
        approval_program=approval_program_compiled,
        clear_program=clear_program_compiled,
        global_schema=global_schema,
        local_schema=local_schema,
        app_args=app_args,
        extra_pages=3  # Additional storage pages if needed
    )
    
    # Sign transaction
    signed_txn = txn.sign(creator_private_key)
    
    # Send transaction
    print("Sending transaction...")
    tx_id = client.send_transaction(signed_txn)
    print(f"Transaction ID: {tx_id}")
    
    # Wait for confirmation
    confirmed_txn = wait_for_confirmation(client, tx_id)
    
    # Get application ID
    app_id = confirmed_txn["application-index"]
    app_address = get_application_address(app_id)
    
    print("\n" + "="*60)
    print("CONTRACT DEPLOYED SUCCESSFULLY!")
    print("="*60)
    print(f"Application ID: {app_id}")
    print(f"Escrow Address: {app_address}")
    print(f"View on AlgoExplorer:")
    print(f"   https://testnet.algoexplorer.io/application/{app_id}")
    print("="*60)
    
    # Save deployment info
    with open("deployment_info.txt", "w") as f:
        f.write(f"Application ID: {app_id}\n")
        f.write(f"Escrow Address: {app_address}\n")
        f.write(f"Creator Address: {creator_address}\n")
        f.write(f"Weekly Amount: {WEEKLY_AMOUNT / 1_000_000} ALGO\n")
        f.write(f"AlgoExplorer: https://testnet.algoexplorer.io/application/{app_id}\n")
    
    print("\nDeployment info saved to: deployment_info.txt")
    
    # Fund the escrow account (required for inner transactions)
    print("\nFunding escrow account for inner transactions...")
    fund_txn = transaction.PaymentTxn(
        sender=creator_address,
        sp=params,
        receiver=app_address,
        amt=200_000  # 0.2 ALGO for minimum balance + fees
    )
    signed_fund_txn = fund_txn.sign(creator_private_key)
    fund_tx_id = client.send_transaction(signed_fund_txn)
    wait_for_confirmation(client, fund_tx_id)
    print("Escrow funded successfully!")
    
    return app_id, app_address

if __name__ == "__main__":
    try:
        deploy_contract()
    except Exception as e:
        print(f"\nDeployment failed: {str(e)}")
        import traceback
        traceback.print_exc()