"""Typed request/response models for the blockchain settlement service."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from typing import Any

from .commitments import (
    CommitmentError,
    amount_tnd_to_millimes,
    build_approval_reference,
    build_commitment_hash,
    build_policy_exempt_reference,
    build_settlement_reference,
    ensure_bytes32,
    validate_project_reference,
)


class SettlementValidationError(ValueError):
    """Raised when a settlement request is malformed or unauthorized."""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class SettlementInstruction:
    """Validated instruction sent to ``TuniSovereignLedger.recordSettlement``."""

    commitment_hash: str
    settlement_reference: str
    approval_reference: str
    project_reference: str
    amount_millimes: int
    approval_required: bool = True
    approval_id: int | None = None
    thread_id: str = ""
    proposal_id: int | None = None
    settlement_request_id: int | str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> "SettlementInstruction":
        """Return a normalized copy or raise ``SettlementValidationError``."""

        try:
            commitment_hash = ensure_bytes32(self.commitment_hash, "commitment_hash")
            settlement_reference = ensure_bytes32(
                self.settlement_reference, "settlement_reference"
            )
            approval_reference = ensure_bytes32(
                self.approval_reference, "approval_reference"
            )
            project_reference = validate_project_reference(self.project_reference)
            amount_millimes = int(self.amount_millimes)
        except (CommitmentError, TypeError, ValueError) as exc:
            raise SettlementValidationError(str(exc)) from exc

        if amount_millimes <= 0:
            raise SettlementValidationError("amount_millimes must be greater than zero.")
        if self.approval_required and not self.approval_id:
            raise SettlementValidationError(
                "approval_required=True requires a positive approval_id."
            )

        return replace(
            self,
            commitment_hash=commitment_hash,
            settlement_reference=settlement_reference,
            approval_reference=approval_reference,
            project_reference=project_reference,
            amount_millimes=amount_millimes,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SettlementReceipt:
    """Structured receipt returned by the service and the HTTP bridge."""

    status: str
    commitment_hash: str
    transaction_hash: str = ""
    chain_id: int | None = None
    contract_address: str = ""
    block_number: int | None = None
    project_reference: str = ""
    amount_millimes: int = 0
    settlement_reference: str = ""
    approval_reference: str = ""
    confirmed_at: str | None = None
    error: str = ""
    provenance: str = "blockchain"
    mocked: bool = False
    proof_type: str = "salted-sha256-commitment"
    is_zero_knowledge: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_agent_receipt(self, settlement_request_id: int | str) -> dict[str, Any]:
        """Project to Student 3's strict ``BlockchainReceipt`` schema.

        Student 3 only accepts ``CONFIRMED``, ``FAILED``, ``PENDING`` or
        ``NOT_SUBMITTED``; ``BLOCKED`` local validation is mapped to ``FAILED``.
        """

        status = self.status
        if status == "BLOCKED":
            status = "FAILED"
        return {
            "settlement_request_id": int(settlement_request_id),
            "tx_hash": self.transaction_hash,
            "status": status,
            "block_number": self.block_number,
            "chain_id": self.chain_id,
            "contract_address": self.contract_address,
            "provenance": "blockchain",
            "mocked": False,
            "confirmed_at": self.confirmed_at,
            "error": self.error,
        }

    def to_django_receipt(self) -> dict[str, Any]:
        """Project to the fields of Student 1's ``OnChainZKReceipt`` model."""

        return {
            "commitment_hash": self.commitment_hash,
            "transaction_hash": self.transaction_hash,
            "chain_id": self.chain_id,
            "contract_address": self.contract_address,
            "block_number": self.block_number,
            "status": self.status,
            "project_reference": self.project_reference,
            "public_inputs_json": {
                "amount_millimes": self.amount_millimes,
                "settlement_reference": self.settlement_reference,
                "approval_reference": self.approval_reference,
                "proof_type": self.proof_type,
                "is_zero_knowledge": self.is_zero_knowledge,
            },
            "network_name": "Foundry-Anvil-Local",
        }


def instruction_from_agent_payload(
    payload: dict[str, Any],
    *,
    default_project_reference: str | None = None,
) -> SettlementInstruction:
    """Parse Student 3's ``SettlementRequest`` JSON into an instruction.

    Expected (subset of) fields::

        {
          "id": 1,
          "thread_id": "baladiya-demo-001",
          "proposal_id": 21,
          "approval_id": 3,
          "amount_tnd": 1220.025,
          "commitment": "0x...64 hex...",
          "project_reference": "PROJECT-00021"
        }

    Optional fields (for the richer Django bridge):
    ``approval_required``, ``approval_code``, ``settlement_reference``,
    ``approval_reference`` and ``amount_millimes``.
    """

    if not isinstance(payload, dict):
        raise SettlementValidationError("The settlement payload must be an object.")

    try:
        request_id = int(payload["id"])
        proposal_id = int(payload["proposal_id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise SettlementValidationError(
            "id and proposal_id are required positive integers."
        ) from exc
    if request_id <= 0 or proposal_id <= 0:
        raise SettlementValidationError("id and proposal_id must be positive.")

    thread_id = str(payload.get("thread_id") or "").strip()
    if not thread_id:
        raise SettlementValidationError("thread_id is required.")

    try:
        approval_id = int(payload.get("approval_id") or 0)
    except (TypeError, ValueError) as exc:
        raise SettlementValidationError("approval_id must be an integer.") from exc
    approval_code = str(payload.get("approval_code") or "").strip()
    approval_required = payload.get("approval_required")
    if approval_required is None:
        # Student 3 always sends ``approval_id`` (0 when policy did not require
        # a human decision). An *absent* field is treated as approval required
        # so an incomplete request can never bypass the gate by omission.
        approval_required = True if "approval_id" not in payload else approval_id > 0
    approval_required = bool(approval_required)
    if approval_required and approval_id <= 0 and not approval_code:
        raise SettlementValidationError(
            "approval_required=True requires a positive approval_id or approval_code."
        )

    project_reference = (
        payload.get("project_reference")
        or default_project_reference
        or f"PROJECT-{proposal_id:05d}"
    )

    try:
        settlement_reference = payload.get("settlement_reference")
        if settlement_reference:
            settlement_reference = ensure_bytes32(
                str(settlement_reference), "settlement_reference"
            )
        else:
            settlement_reference = build_settlement_reference(
                thread_id, proposal_id, request_id
            )

        approval_reference = payload.get("approval_reference")
        if approval_reference:
            approval_reference = ensure_bytes32(
                str(approval_reference), "approval_reference"
            )
        elif approval_required:
            approval_reference = build_approval_reference(approval_id, approval_code)
        else:
            approval_reference = build_policy_exempt_reference(settlement_reference)

        if "amount_millimes" in payload and payload["amount_millimes"] is not None:
            amount_millimes = int(payload["amount_millimes"])
        else:
            amount_millimes = amount_tnd_to_millimes(payload.get("amount_tnd"))

        commitment_hash = payload.get("commitment") or payload.get("commitment_hash")
        if commitment_hash:
            commitment_hash = ensure_bytes32(str(commitment_hash), "commitment")
        else:
            commitment_hash = build_commitment_hash(
                project_reference=project_reference,
                settlement_reference=settlement_reference,
                approval_reference=approval_reference,
                amount_millimes=amount_millimes,
            )
    except CommitmentError as exc:
        raise SettlementValidationError(str(exc)) from exc

    instruction = SettlementInstruction(
        commitment_hash=commitment_hash,
        settlement_reference=settlement_reference,
        approval_reference=approval_reference,
        project_reference=project_reference,
        amount_millimes=amount_millimes,
        approval_required=approval_required,
        approval_id=approval_id or None,
        thread_id=thread_id,
        proposal_id=proposal_id,
        settlement_request_id=request_id,
        metadata={
            "approval_code": approval_code,
            "approval_required": approval_required,
            "source": "agent",
        },
    )
    return instruction.validate()
