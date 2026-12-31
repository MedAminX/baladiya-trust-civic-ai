"""Live Anvil integration test (skipped unless explicitly enabled).

Run after deploying the contract::

    $env:BALADIYA_LIVE_BLOCKCHAIN = "1"
    $env:WEB3_RPC_URL = "http://127.0.0.1:8545"
    $env:WEB3_CONTRACT_ADDRESS = "0x..."
    $env:WEB3_PRIVATE_KEY = "0x..."
    python -m pytest tests/test_blockchain_live.py -v
"""

from __future__ import annotations

import os
import time

import pytest

from web3 import Web3

from web3_service.client import LedgerClient
from web3_service.deploy import verify_commitment_on_chain
from web3_service.models import instruction_from_agent_payload
from web3_service.service import SettlementService

pytestmark = pytest.mark.skipif(
    os.getenv("BALADIYA_LIVE_BLOCKCHAIN", "").strip() not in {"1", "true", "yes"},
    reason="Set BALADIYA_LIVE_BLOCKCHAIN=1 with WEB3_* variables to run the live chain test.",
)

RPC_URL = os.getenv("WEB3_RPC_URL", "http://127.0.0.1:8545")
CONTRACT_ADDRESS = os.getenv("WEB3_CONTRACT_ADDRESS", "")
PRIVATE_KEY = os.getenv("WEB3_PRIVATE_KEY", "")


def _client() -> LedgerClient:
    return LedgerClient(
        rpc_url=RPC_URL,
        contract_address=CONTRACT_ADDRESS,
        private_key=PRIVATE_KEY,
        timeout_s=60,
    )


def test_anvil_settlement_round_trip() -> None:
    if not CONTRACT_ADDRESS or not PRIVATE_KEY:
        pytest.skip("WEB3_CONTRACT_ADDRESS and WEB3_PRIVATE_KEY are required.")

    client = _client()
    health = client.health()
    assert health["connected"] is True, health
    assert health["contract_code_present"] is True, health

    stamp = int(time.time() * 1000)
    payload = {
        "id": stamp,
        "thread_id": f"baladiya-live-{stamp}",
        "proposal_id": 4242,
        "approval_id": 77,
        "amount_tnd": 1220.025,
        "project_reference": "PROJECT-04242",
    }
    instruction = instruction_from_agent_payload(payload)
    service = SettlementService(client)
    receipt = service.settle(payload)

    assert receipt.status == "CONFIRMED", receipt.error
    assert receipt.transaction_hash.startswith("0x")
    assert len(receipt.transaction_hash) == 66
    assert receipt.block_number and receipt.block_number > 0
    assert receipt.chain_id == 31337
    assert Web3.is_address(receipt.contract_address)

    w3 = Web3(Web3.HTTPProvider(RPC_URL))
    tx_receipt = w3.eth.get_transaction_receipt(receipt.transaction_hash)
    assert int(tx_receipt["status"]) == 1
    assert int(tx_receipt["blockNumber"]) == receipt.block_number

    on_chain = verify_commitment_on_chain(
        RPC_URL, CONTRACT_ADDRESS, instruction.commitment_hash
    )
    assert on_chain["commitment_hash"] == instruction.commitment_hash
    assert on_chain["settlement_reference"] == instruction.settlement_reference
    assert on_chain["approval_reference"] == instruction.approval_reference
    assert on_chain["project_reference"] == "PROJECT-04242"
    assert on_chain["amount_millimes"] == 1_220_025

    # Duplicate submission must be refused before signing a second transaction.
    duplicate = service.settle(payload)
    assert duplicate.status == "FAILED"
    assert "already anchored" in duplicate.error


def test_anvil_unreachable_rpc_is_reported_not_confirmed() -> None:
    client = LedgerClient(
        rpc_url="http://127.0.0.1:59999",
        contract_address=CONTRACT_ADDRESS or "0x5FbDB2315678afecb367f032d93F642f64180aa3",
        private_key=PRIVATE_KEY or "0x" + "11" * 32,
        timeout_s=1,
    )
    health = client.health()
    assert health["connected"] is False
    receipt = SettlementService(client).settle(
        {
            "id": 1,
            "thread_id": "baladiya-live-unreachable",
            "proposal_id": 1,
            "approval_id": 1,
            "amount_tnd": 10,
        }
    )
    assert receipt.status == "FAILED"
    assert "reach" in receipt.error.lower()
    assert receipt.transaction_hash == ""
