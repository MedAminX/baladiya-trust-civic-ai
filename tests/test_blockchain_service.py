"""Unit tests for the Student 4 blockchain settlement package.

These tests never touch a real chain. They prove that the service refuses
malformed/unauthorized requests and never reports ``CONFIRMED`` without a
valid, mined transaction receipt.
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from typing import Any

import pytest

from web3_service.bridge import build_server
from web3_service.commitments import (
    CommitmentError,
    ZERO_BYTES32,
    amount_tnd_to_millimes,
    build_approval_reference,
    build_commitment_hash,
    build_policy_exempt_reference,
    build_settlement_reference,
    ensure_bytes32,
    validate_project_reference,
)
from web3_service.models import (
    SettlementInstruction,
    SettlementReceipt,
    SettlementValidationError,
    instruction_from_agent_payload,
)
from web3_service.service import SettlementService

COMMITMENT = "0x" + "ab" * 32
SETTLEMENT_REF = "0x" + "cd" * 32
APPROVAL_REF = "0x" + "ef" * 32
TX_HASH = "0x" + "12" * 32


# --------------------------------------------------------------------- helpers
class FakeClient:
    def __init__(
        self,
        *,
        settled: bool = False,
        receipt: SettlementReceipt | None = None,
        raise_error: Exception | None = None,
    ) -> None:
        self.settled = settled
        self.receipt = receipt
        self.raise_error = raise_error
        self.recorded: list[SettlementInstruction] = []
        self.read_calls = 0

    def is_settled(self, commitment_hash: str) -> bool:
        self.read_calls += 1
        return self.settled

    def record_settlement(self, instruction: SettlementInstruction) -> SettlementReceipt:
        self.recorded.append(instruction)
        if self.raise_error is not None:
            raise self.raise_error
        if self.receipt is not None:
            return self.receipt
        return SettlementReceipt(
            status="CONFIRMED",
            commitment_hash=instruction.commitment_hash,
            transaction_hash=TX_HASH,
            chain_id=31337,
            contract_address="0x5FbDB2315678afecb367f032d93F642f64180aa3",
            block_number=7,
            project_reference=instruction.project_reference,
            amount_millimes=instruction.amount_millimes,
            settlement_reference=instruction.settlement_reference,
            approval_reference=instruction.approval_reference,
            confirmed_at="2026-01-01T00:00:00+00:00",
        )

    def health(self) -> dict[str, Any]:
        return {"status": "ok", "connected": True, "chain_id": 31337}

    def get_settlement(self, commitment_hash: str) -> dict[str, Any]:
        return {"commitment_hash": commitment_hash, "project_reference": "PROJECT-00021"}


def payload(**overrides: Any) -> dict[str, Any]:
    base = {
        "id": 7,
        "thread_id": "baladiya-test-001",
        "proposal_id": 21,
        "approval_id": 5,
        "amount_tnd": 1220.025,
        "project_reference": "PROJECT-00021",
        "commitment": COMMITMENT,
    }
    base.update(overrides)
    return base


def instruction(**overrides: Any) -> SettlementInstruction:
    base = dict(
        commitment_hash=COMMITMENT,
        settlement_reference=SETTLEMENT_REF,
        approval_reference=APPROVAL_REF,
        project_reference="PROJECT-00021",
        amount_millimes=1_220_025,
        approval_required=True,
        approval_id=5,
        thread_id="baladiya-test-001",
        proposal_id=21,
        settlement_request_id=7,
    )
    base.update(overrides)
    return SettlementInstruction(**base).validate()


# ----------------------------------------------------------------- commitments
def test_amount_conversion_is_exact() -> None:
    assert amount_tnd_to_millimes("1220.025") == 1_220_025
    assert amount_tnd_to_millimes(0.001) == 1
    assert amount_tnd_to_millimes(1) == 1000


@pytest.mark.parametrize("value", [0, -1, "not-a-number", float("inf")])
def test_amount_conversion_rejects_invalid(value: Any) -> None:
    with pytest.raises(CommitmentError):
        amount_tnd_to_millimes(value)


def test_bytes32_validation() -> None:
    assert ensure_bytes32(COMMITMENT.upper().replace("0X", "0x")) == COMMITMENT
    with pytest.raises(CommitmentError):
        ensure_bytes32(ZERO_BYTES32)
    with pytest.raises(CommitmentError):
        ensure_bytes32("0x1234")
    with pytest.raises(CommitmentError):
        ensure_bytes32(42)  # type: ignore[arg-type]


def test_project_reference_rejects_personal_data() -> None:
    assert validate_project_reference("PROJECT-00021") == "PROJECT-00021"
    for bad in ["", "citizen@example.tn", "Ahmed Ben Ali", "PROJECT 21", "A" * 65]:
        with pytest.raises(CommitmentError):
            validate_project_reference(bad)


def test_commitment_is_deterministic_and_salt_sensitive() -> None:
    common = dict(
        project_reference="PROJECT-00021",
        settlement_reference=SETTLEMENT_REF,
        approval_reference=APPROVAL_REF,
        amount_millimes=1_220_025,
    )
    first = build_commitment_hash(**common, salt="alpha")
    second = build_commitment_hash(**common, salt="alpha")
    salted = build_commitment_hash(**common, salt="beta")
    assert first == second
    assert first != salted
    assert len(first) == 66


def test_references_bind_their_inputs() -> None:
    first = build_settlement_reference("thread-a", 21, 7)
    second = build_settlement_reference("thread-a", 21, 8)
    assert first != second
    assert build_approval_reference(5) != build_approval_reference(6)
    assert build_policy_exempt_reference(first) != build_policy_exempt_reference(second)


# ---------------------------------------------------------------------- models
def test_parse_agent_payload() -> None:
    parsed = instruction_from_agent_payload(payload())
    assert parsed.commitment_hash == COMMITMENT
    assert parsed.amount_millimes == 1_220_025
    assert parsed.approval_id == 5
    assert len(parsed.settlement_reference) == 66
    assert len(parsed.approval_reference) == 66


def test_parse_payload_without_approval_is_policy_exempt() -> None:
    parsed = instruction_from_agent_payload(
        payload(approval_id=0, approval_required=False)
    )
    assert parsed.approval_required is False
    assert parsed.approval_id is None
    assert parsed.approval_reference not in {"", ZERO_BYTES32}

    implicit = instruction_from_agent_payload(payload(approval_id=0))
    assert implicit.approval_required is False


def test_parse_payload_requiring_approval_without_id_is_rejected() -> None:
    incomplete = payload()
    incomplete.pop("approval_id")
    with pytest.raises(SettlementValidationError):
        instruction_from_agent_payload(incomplete)

    with pytest.raises(SettlementValidationError):
        instruction_from_agent_payload(payload(approval_id=0, approval_required=True))


@pytest.mark.parametrize(
    "overrides",
    [
        {"id": 0},
        {"proposal_id": 0},
        {"thread_id": ""},
        {"commitment": "0x1234"},
        {"project_reference": "citizen@example.tn"},
        {"amount_tnd": 0},
    ],
)
def test_parse_payload_rejects_malformed_fields(overrides: dict[str, Any]) -> None:
    with pytest.raises(SettlementValidationError):
        instruction_from_agent_payload(payload(**overrides))


# --------------------------------------------------------------------- service
def test_service_confirms_only_after_verified_receipt() -> None:
    client = FakeClient()
    service = SettlementService(client)
    receipt = service.settle(payload())
    assert receipt.status == "CONFIRMED"
    assert receipt.transaction_hash == TX_HASH
    assert receipt.block_number == 7
    assert len(client.recorded) == 1


def test_service_blocks_request_when_approval_missing() -> None:
    client = FakeClient()
    service = SettlementService(client)
    receipt = service.settle(payload(approval_id=0, approval_required=False))
    # approval_required=False is an explicit policy exemption, not a block.
    assert receipt.status == "CONFIRMED"

    blocked = service.settle(payload(approval_id=0, approval_required=True))
    assert blocked.status == "BLOCKED"
    assert "approval" in blocked.error.lower()
    assert len(client.recorded) == 1


def test_service_rejects_malformed_payload_without_calling_client() -> None:
    client = FakeClient()
    service = SettlementService(client)
    receipt = service.settle(payload(amount_tnd=-1))
    assert receipt.status == "BLOCKED"
    assert client.recorded == []


def test_service_refuses_duplicate_commitment() -> None:
    client = FakeClient(settled=True)
    service = SettlementService(client)
    receipt = service.settle(payload())
    assert receipt.status == "FAILED"
    assert "already anchored" in receipt.error
    assert client.recorded == []


def test_service_does_not_trust_confirmed_without_tx_hash() -> None:
    receipt = SettlementReceipt(
        status="CONFIRMED",
        commitment_hash=COMMITMENT,
        transaction_hash="",
        block_number=3,
    )
    service = SettlementService(FakeClient(receipt=receipt))
    result = service.settle(payload())
    assert result.status == "FAILED"
    assert "transaction hash" in result.error


def test_service_does_not_trust_confirmed_without_block() -> None:
    receipt = SettlementReceipt(
        status="CONFIRMED",
        commitment_hash=COMMITMENT,
        transaction_hash=TX_HASH,
        block_number=None,
    )
    service = SettlementService(FakeClient(receipt=receipt))
    result = service.settle(payload())
    assert result.status == "FAILED"
    assert "block number" in result.error


def test_service_detects_mismatched_commitment() -> None:
    receipt = SettlementReceipt(
        status="CONFIRMED",
        commitment_hash="0x" + "99" * 32,
        transaction_hash=TX_HASH,
        block_number=3,
    )
    service = SettlementService(FakeClient(receipt=receipt))
    result = service.settle(payload())
    assert result.status == "FAILED"
    assert "does not match" in result.error


def test_service_maps_adapter_exception_to_failed() -> None:
    service = SettlementService(FakeClient(raise_error=TimeoutError("rpc timeout")))
    result = service.settle(payload())
    assert result.status == "FAILED"
    assert "TimeoutError" in result.error


def test_service_propagates_failed_receipt() -> None:
    receipt = SettlementReceipt(
        status="FAILED",
        commitment_hash=COMMITMENT,
        error="reverted",
    )
    service = SettlementService(FakeClient(receipt=receipt))
    result = service.settle(payload())
    assert result.status == "FAILED"
    assert result.error == "reverted"


def test_service_health_and_read() -> None:
    service = SettlementService(FakeClient())
    assert service.health()["status"] == "ok"
    assert service.is_settled(COMMITMENT) is False


def test_receipt_projection_schemas() -> None:
    receipt = SettlementReceipt(
        status="CONFIRMED",
        commitment_hash=COMMITMENT,
        transaction_hash=TX_HASH,
        chain_id=31337,
        contract_address="0x5FbDB2315678afecb367f032d93F642f64180aa3",
        block_number=7,
    )
    agent_receipt = receipt.to_agent_receipt(7)
    assert set(agent_receipt) == {
        "settlement_request_id",
        "tx_hash",
        "status",
        "block_number",
        "chain_id",
        "contract_address",
        "provenance",
        "mocked",
        "confirmed_at",
        "error",
    }
    assert agent_receipt["mocked"] is False
    assert agent_receipt["provenance"] == "blockchain"
    django_receipt = receipt.to_django_receipt()
    assert django_receipt["commitment_hash"] == COMMITMENT
    assert django_receipt["public_inputs_json"]["is_zero_knowledge"] is False


# ---------------------------------------------------------------------- bridge
@pytest.fixture()
def bridge_url():
    server = build_server(port=0, service=SettlementService(FakeClient()))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    try:
        yield f"http://{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _post(
    url: str, body: bytes, headers: dict[str, str] | None = None
) -> tuple[int, dict[str, Any]]:
    request_headers = {"Content-Type": "application/json"}
    request_headers.update(headers or {})
    request = urllib.request.Request(
        url, data=body, headers=request_headers, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_bridge_health(bridge_url: str) -> None:
    with urllib.request.urlopen(f"{bridge_url}/health", timeout=5) as response:
        payload = json.loads(response.read())
    assert payload["status"] == "ok"


def test_bridge_accepts_valid_settlement(bridge_url: str) -> None:
    status, body = _post(f"{bridge_url}/settle", json.dumps(payload()).encode())
    assert status == 200
    assert body["status"] == "CONFIRMED"
    assert body["tx_hash"] == TX_HASH
    assert body["settlement_request_id"] == 7


def test_bridge_rejects_malformed_json(bridge_url: str) -> None:
    status, body = _post(f"{bridge_url}/settle", b"{not json")
    assert status == 400
    assert "JSON" in body["error"]


def test_bridge_rejects_missing_approval(bridge_url: str) -> None:
    status, body = _post(
        f"{bridge_url}/settle",
        json.dumps(payload(approval_id=0, approval_required=True)).encode(),
    )
    assert status == 400
    assert "approval" in body["error"].lower()


def test_bridge_enforces_optional_token(bridge_url: str, monkeypatch) -> None:
    monkeypatch.setenv("BALADIYA_SETTLEMENT_TOKEN", "test-token")
    body = json.dumps(payload()).encode()
    status, response = _post(f"{bridge_url}/settle", body)
    assert status == 401
    assert "token" in response["error"].lower()

    status, response = _post(
        f"{bridge_url}/settle", body, {"Authorization": "Bearer test-token"}
    )
    assert status == 200
    assert response["status"] == "CONFIRMED"


def test_bridge_returns_404_for_unknown_route(bridge_url: str) -> None:
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        urllib.request.urlopen(f"{bridge_url}/nope", timeout=5)
    assert excinfo.value.code == 404
