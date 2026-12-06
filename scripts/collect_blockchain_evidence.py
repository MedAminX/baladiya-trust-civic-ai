"""Collect reproducible evidence for the Anvil settlement transaction.

This script writes only public chain data (addresses, hashes, block numbers,
event arguments). It never writes a private key.

Usage::

    $env:WEB3_TX_HASH = "0x..."
    python scripts/collect_blockchain_evidence.py --output docs/evidence/anvil-settlement.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from web3 import Web3

from web3_service.artifacts import load_abi
from web3_service.deploy import load_latest_deployment


def _hex(value: Any) -> Any:
    if isinstance(value, (bytes, bytearray)):
        return "0x" + bytes(value).hex()
    if isinstance(value, int):
        return value
    return value


def collect(rpc_url: str, tx_hash: str, commitment_hash: str | None) -> dict[str, Any]:
    w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 30}))
    if not w3.is_connected():
        raise SystemExit(f"Cannot reach {rpc_url}")

    deployment = load_latest_deployment() or {}
    contract_address = (
        os.getenv("WEB3_CONTRACT_ADDRESS")
        or os.getenv("CONTRACT_ADDRESS")
        or deployment.get("contract_address", "")
    )
    contract = w3.eth.contract(
        address=Web3.to_checksum_address(contract_address), abi=load_abi()
    )

    tx = w3.eth.get_transaction(tx_hash)
    receipt = w3.eth.get_transaction_receipt(tx_hash)
    events = contract.events.SettlementRecorded().process_receipt(receipt)
    decoded_events = [
        {
            "event": event["event"],
            "block_number": int(event["blockNumber"]),
            "transaction_hash": Web3.to_hex(event["transactionHash"]),
            "log_index": int(event["logIndex"]),
            "args": {
                key: _hex(value) if not isinstance(value, str) else value
                for key, value in event["args"].items()
            },
        }
        for event in events
    ]

    selected_commitment = commitment_hash
    if not selected_commitment and decoded_events:
        selected_commitment = decoded_events[0]["args"]["commitmentHash"]
    on_chain = None
    if selected_commitment:
        result = contract.functions.getSettlement(
            Web3.to_bytes(hexstr=selected_commitment)
        ).call()
        on_chain = {
            "commitment_hash": Web3.to_hex(result[0]),
            "settlement_reference": Web3.to_hex(result[1]),
            "approval_reference": Web3.to_hex(result[2]),
            "project_reference": result[3],
            "amount_millimes": int(result[4]),
            "recorded_at": int(result[5]),
            "recorded_by": result[6],
        }

    return {
        "network": {
            "rpc_url": rpc_url,
            "chain_id": int(w3.eth.chain_id),
            "latest_block": int(w3.eth.block_number),
        },
        "contract": {
            "name": "TuniSovereignLedger",
            "address": Web3.to_checksum_address(contract_address),
            "runtime_code_sha256": "0x" + Web3.keccak(w3.eth.get_code(contract_address)).hex(),
            "abi_path": "contracts/abi/TuniSovereignLedger.json",
        },
        "deployment": deployment,
        "transaction": {
            "hash": Web3.to_hex(receipt["transactionHash"]),
            "from": tx["from"],
            "to": tx["to"],
            "block_number": int(receipt["blockNumber"]),
            "block_hash": Web3.to_hex(receipt["blockHash"]),
            "status": int(receipt["status"]),
            "gas_used": int(receipt["gasUsed"]),
            "effective_gas_price": int(receipt.get("effectiveGasPrice", 0)),
            "logs_count": len(receipt["logs"]),
        },
        "events": decoded_events,
        "on_chain_settlement": on_chain,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect public Anvil evidence.")
    parser.add_argument(
        "--rpc-url", default=os.getenv("WEB3_RPC_URL", "http://127.0.0.1:8545")
    )
    parser.add_argument("--tx-hash", default=os.getenv("WEB3_TX_HASH", ""))
    parser.add_argument("--commitment", default=os.getenv("WEB3_COMMITMENT_HASH", ""))
    parser.add_argument(
        "--output",
        default="docs/evidence/anvil-settlement.json",
    )
    args = parser.parse_args()
    if not args.tx_hash:
        parser.error("--tx-hash or WEB3_TX_HASH is required.")

    evidence = collect(args.rpc_url, args.tx_hash, args.commitment or None)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(evidence, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
