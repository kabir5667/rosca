"""
Test script for ROSCA smart contract
1. Compiles PyTeal to TEAL
2. Deploys a fresh contract to TestNet
3. Runs full flow: opt-in (3 members) -> start circle -> payments -> distribute -> advance
"""
from algosdk import account, mnemonic, transaction
from algosdk.v2client import algod
from algosdk.logic import get_application_address
import sys
import os

script_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(script_dir)
sys.path.insert(0, project_root)
os.chdir(project_root)

from config.config import get_algod_client, CREATOR_MNEMONIC, WEEKLY_AMOUNT

def wait_for_confirmation(client, txid):
    last_round = client.status().get("last-round")
    txinfo = client.pending_transaction_info(txid)
    while not (txinfo.get("confirmed-round") and txinfo.get("confirmed-round") > 0):
        last_round += 1
        client.status_after_block(last_round)
        txinfo = client.pending_transaction_info(txid)
    return txinfo

def run_test():
    client = get_algod_client()
    creator_private_key = mnemonic.to_private_key(CREATOR_MNEMONIC)
    creator_address = account.address_from_private_key(creator_private_key)

    print("=" * 50)
    print("ROSCA Contract Test (Fresh Deploy + Full Flow)")
    print("=" * 50)

    # Step A: Compile contract
    print("\n[A] Compiling PyTeal to TEAL...")
    import importlib.util
    compile_spec = importlib.util.spec_from_file_location(
        "compile_contract",
        os.path.join(project_root, "scripts", "compile_contract.py")
    )
    compile_mod = importlib.util.module_from_spec(compile_spec)
    compile_spec.loader.exec_module(compile_mod)
    compile_mod.compile_contract()

    print(f"Creator: {creator_address}")
    print(f"Weekly amount: {WEEKLY_AMOUNT / 1_000_000} ALGO")
    balance = client.account_info(creator_address).get("amount", 0) / 1_000_000
    print(f"Creator balance: {balance} ALGO")
    if balance < 7:
        raise Exception(
            f"Insufficient balance ({balance} ALGO). Need ~7+ ALGO (deploy + test). "
            "Get TestNet ALGO: https://testnet.algoexplorer.io/dispenser"
        )

    params = client.suggested_params()

    # Step B: Clear old app opt-ins (frees min balance)
    print("\n[B] Clearing old app opt-ins (if any)...")
    try:
        acct = client.account_info(creator_address)
        for app in acct.get("apps-local-state", []):
            old_app = app["id"]
            # Clear all apps to free min balance (we'll opt-in to current app later)
            close_txn = transaction.ApplicationClearStateTxn(
                sender=creator_address, sp=params, index=old_app
            )
            txid = client.send_transaction(close_txn.sign(creator_private_key))
            wait_for_confirmation(client, txid)
            print(f"  Cleared from app {old_app}")
    except Exception as e:
        print(f"  (skip: {e})")

    # Step C: Deploy fresh contract
    print("\n[C] Deploying fresh ROSCA contract...")
    deploy_spec = importlib.util.spec_from_file_location(
        "deploy_contract",
        os.path.join(project_root, "scripts", "deploy_contract.py")
    )
    deploy_mod = importlib.util.module_from_spec(deploy_spec)
    deploy_spec.loader.exec_module(deploy_mod)
    app_id, app_address = deploy_mod.deploy_contract()
    print(f"  Deployed App ID: {app_id}")
    print()

    # Create 2 additional test accounts
    print("[1/7] Creating test accounts...")
    pk2, addr2 = account.generate_account()
    pk3, addr3 = account.generate_account()
    members = [(creator_address, creator_private_key), (addr2, pk2), (addr3, pk3)]
    print(f"  Member 2: {addr2}")
    print(f"  Member 3: {addr3}")

    # Fund new accounts (1.15 ALGO each: opt-in + payment + fees)
    print("\n[2/7] Funding new accounts...")
    for i, (addr, _) in enumerate(members[1:], 2):
        fund_txn = transaction.PaymentTxn(
            sender=creator_address, sp=params, receiver=addr, amt=1_400_000
        )
        txid = client.send_transaction(fund_txn.sign(creator_private_key))
        wait_for_confirmation(client, txid)
        print(f"  Funded member {i}")

    # Opt-in all 3 members
    print("\n[3/7] Opt-in (3 members)...")
    for i, (addr, pk) in enumerate(members, 1):
        optin_txn = transaction.ApplicationOptInTxn(
            sender=addr, sp=params, index=app_id
        )
        txid = client.send_transaction(optin_txn.sign(pk))
        wait_for_confirmation(client, txid)
        print(f"  Member {i} opted in")

    # Start circle (creator only)
    print("\n[4/7] Starting circle...")
    start_txn = transaction.ApplicationNoOpTxn(
        sender=creator_address,
        sp=params,
        index=app_id,
        app_args=[b"start_circle"],
    )
    txid = client.send_transaction(start_txn.sign(creator_private_key))
    wait_for_confirmation(client, txid)
    print("  Circle started!")

    # Each member makes payment (Payment + AppCall in group)
    print("\n[5/7] Members making payments...")
    for i, (addr, pk) in enumerate(members, 1):
        pay_txn = transaction.PaymentTxn(
            sender=addr, sp=params, receiver=app_address, amt=WEEKLY_AMOUNT
        )
        app_txn = transaction.ApplicationNoOpTxn(
            sender=addr, sp=params, index=app_id, app_args=[b"make_payment"]
        )
        gid = transaction.calculate_group_id([pay_txn, app_txn])
        pay_txn.group = gid
        app_txn.group = gid
        signed = [pay_txn.sign(pk), app_txn.sign(pk)]
        txid = client.send_transactions(signed)
        wait_for_confirmation(client, txid)
        print(f"  Member {i} paid 1 ALGO")

    # Distribute payout to member 2 (first recipient)
    # Contract expects Txn.accounts[1] = receiver
    print("\n[6/7] Distributing payout to member 2...")
    recipient = members[1][0]
    dist_txn = transaction.ApplicationNoOpTxn(
        sender=creator_address,
        sp=params,
        index=app_id,
        app_args=[b"distribute_payout"],
        accounts=[creator_address, recipient],  # accounts[1] = recipient
    )
    txid = client.send_transaction(dist_txn.sign(creator_private_key))
    wait_for_confirmation(client, txid)
    print(f"  Paid 3 ALGO to {recipient[:20]}...")

    # Advance round
    print("\n[7/7] Advancing to next round...")
    advance_txn = transaction.ApplicationNoOpTxn(
        sender=creator_address,
        sp=params,
        index=app_id,
        app_args=[b"advance_round"],
    )
    txid = client.send_transaction(advance_txn.sign(creator_private_key))
    wait_for_confirmation(client, txid)
    print("  Round advanced!")

    print("\n" + "=" * 50)
    print("ALL TESTS PASSED!")
    print("=" * 50)

if __name__ == "__main__":
    try:
        run_test()
    except Exception as e:
        print(f"\nTest failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
