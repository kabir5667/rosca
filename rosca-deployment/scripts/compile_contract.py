# scripts/compile_contract.py
from pyteal import *
import sys
import os

# Add the project root directory to Python path
# This allows Python to find the 'contracts' folder
current_dir = os.path.dirname(os.path.abspath(__file__))  # Gets scripts/ directory
project_root = os.path.dirname(current_dir)  # Goes up one level to rosca-deployment/
sys.path.insert(0, project_root)  # Adds rosca-deployment/ to Python path

# Now Python can find the contracts module!
from contracts.rosca_contract import approval_program, clear_state_program

def compile_contract():
    """Compile PyTeal to TEAL"""
    
    print("Compiling smart contract...")
    print(f"Project root: {project_root}")
    
    # Compile approval program
    approval_teal = compileTeal(
        approval_program(), 
        mode=Mode.Application, 
        version=10
    )
    
    # Compile clear state program
    clear_teal = compileTeal(
        clear_state_program(), 
        mode=Mode.Application, 
        version=10
    )
    
    # Define output paths
    contracts_dir = os.path.join(project_root, "contracts")
    approval_path = os.path.join(contracts_dir, "rosca_approval.teal")
    clear_path = os.path.join(contracts_dir, "rosca_clear.teal")
    
    # Save TEAL files
    with open(approval_path, "w") as f:
        f.write(approval_teal)
    
    with open(clear_path, "w") as f:
        f.write(clear_teal)
    
    print("Compilation successful!")
    print(f"Approval program: {approval_path}")
    print(f"   Size: {len(approval_teal)} bytes")
    print(f"Clear program: {clear_path}")
    print(f"   Size: {len(clear_teal)} bytes")
    
    return approval_path, clear_path

if __name__ == "__main__":
    try:
        compile_contract()
    except Exception as e:
        print(f"\nCompilation failed!")
        print(f"Error: {str(e)}")
        import traceback
        traceback.print_exc()