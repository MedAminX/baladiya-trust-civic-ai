"""High-level settlement orchestration.

The service is the only place that decides whether a settlement may be handed
to the chain adapter. It enforces the *local* approval gate and validates the
receipt returned by :class:`web3_service.client.LedgerClient`.

It never mines, never fabricates a hash and never upgrades a failed submission
to ``CONFIRMED``. When the RPC is unavailable or the receipt cannot be
verified, the returned status is ``FAILED`` (or ``BLOCKED`` for local
validation problems) with a non-empty ``error``.
"""

from __future__ import annotations

import logging
import re
import threading
from typing import Any, Protocol

from .commitments import ZERO_BYTES32, ensure_bytes32
from .models import (
    SettlementInstruction,
    SettlementReceipt,
    SettlementValidationError,
    instruction_from_agent_payload,
    utc_now_iso,
)

LOGGER = logging.getLogger(__name__)
TX_HASH_RE = re.compile(r"^0x[0-9a-fA-F]{64}$")


class LedgerAdapter(Protocol):
    """Minimal interface implemented by :class:`LedgerClient` and test doubles."""

    def record_settlement(self, instruction: SettlementInstruction) -> SettlementReceipt: ...

    def is_settled(self, commitment_hash: str) -> bool: ...

    def health(self) -> dict[str, Any]: ...


class SettlementService:
    """Approval-gated settlement service."""

    def __init__(self, client: LedgerAdapter, *, allow_duplicates: bool = False) -> None:
        self.client = client
        self.allow_duplicates = allow_duplicates
        self._lock = threading.Lock()
        self._in_flight: set[str] = set()

    # ----------------------------------------------------------------- public
    def settle(self, payload: dict[str, Any] | SettlementInstruction) -> SettlementReceipt:
        if isinstance(payload, SettlementInstruction):
            try:
                instruction = payload.validate()
            except (SettlementValidationError, ValueError) as exc:
                return self._blocked(
                    payload.commitment_hash,
                    f"Invalid settlement instruction: {exc}",
                )
        else:
            try:
                instruction = instruction_from_agent_payload(payload)
            except (SettlementValidationError, ValueError) as exc:
                return self._blocked(
                    str(payload.get("commitment") or "") if isinstance(payload, dict) else "",
                    f"Rejected settlement request: {exc}",
                )

        rejection = self._check_approval_gate(instruction)
        if rejection:
            return self._blocked(
                instruction.commitment_hash,
                rejection,
                instruction=instruction,
            )

        if not self.allow_duplicates:
            existing = self._already_settled(instruction)
            if existing is not None:
                return existing

        with self._lock:
            if not self.allow_duplicates and instruction.commitment_hash in self._in_flight:
                return SettlementReceipt(
                    status="PENDING",
                    commitment_hash=instruction.commitment_hash,
                    transaction_hash="",
                    project_reference=instruction.project_reference,
                    amount_millimes=instruction.amount_millimes,
                    settlement_reference=instruction.settlement_reference,
                    approval_reference=instruction.approval_reference,
                    error="An identical settlement is already being submitted.",
                )
            self._in_flight.add(instruction.commitment_hash)

        try:
            receipt = self.client.record_settlement(instruction)
        except Exception as exc:  # defensive: adapters must not crash the bridge
            LOGGER.exception("Settlement submission raised unexpectedly")
            return SettlementReceipt(
                status="FAILED",
                commitment_hash=instruction.commitment_hash,
                project_reference=instruction.project_reference,
                amount_millimes=instruction.amount_millimes,
                settlement_reference=instruction.settlement_reference,
                approval_reference=instruction.approval_reference,
                confirmed_at=None,
                error=f"Settlement adapter error: {type(exc).__name__}: {exc}",
                provenance="blockchain",
                mocked=False,
            )
        finally:
            with self._lock:
                self._in_flight.discard(instruction.commitment_hash)

        return self._verify_receipt(instruction, receipt)

    def health(self) -> dict[str, Any]:
        try:
            payload = self.client.health()
        except Exception as exc:
            return {
                "status": "error",
                "error": f"{type(exc).__name__}: {exc}",
            }
        payload = dict(payload)
        payload.setdefault("status", "unknown")
        return payload

    def is_settled(self, commitment_hash: str) -> bool:
        return bool(self.client.is_settled(commitment_hash))

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def _check_approval_gate(instruction: SettlementInstruction) -> str:
        """Return an error string when the human approval gate is not satisfied."""

        if instruction.approval_reference == ZERO_BYTES32:
            return "The approval reference is missing; human approval is required."
        if instruction.approval_required and not instruction.approval_id:
            return (
                "Human approval is required for this settlement but no approval id "
                "was supplied. The request was not submitted."
            )
        return ""

    def _already_settled(
        self, instruction: SettlementInstruction
    ) -> SettlementReceipt | None:
        try:
            settled = self.client.is_settled(instruction.commitment_hash)
        except Exception as exc:
            # A read failure must not silently allow a duplicate; it is surfaced
            # as a hard failure and nothing is submitted.
            return SettlementReceipt(
                status="FAILED",
                commitment_hash=instruction.commitment_hash,
                project_reference=instruction.project_reference,
                amount_millimes=instruction.amount_millimes,
                settlement_reference=instruction.settlement_reference,
                approval_reference=instruction.approval_reference,
                error=f"Could not check whether the settlement already exists: {exc}",
                provenance="blockchain",
                mocked=False,
            )
        if not settled:
            return None
        return SettlementReceipt(
            status="FAILED",
            commitment_hash=instruction.commitment_hash,
            transaction_hash="",
            project_reference=instruction.project_reference,
            amount_millimes=instruction.amount_millimes,
            settlement_reference=instruction.settlement_reference,
            approval_reference=instruction.approval_reference,
            error=(
                "This commitment hash is already anchored on-chain; the duplicate "
                "request was not submitted."
            ),
            provenance="blockchain",
            mocked=False,
        )

    @staticmethod
    def _verify_receipt(
        instruction: SettlementInstruction, receipt: SettlementReceipt
    ) -> SettlementReceipt:
        """Trust a receipt only when it is internally consistent and confirmed."""

        if receipt is None:
            return SettlementService._failed_from_instruction(
                instruction, "The settlement adapter returned no receipt."
            )
        if receipt.status != "CONFIRMED":
            return receipt
        if not TX_HASH_RE.match(receipt.transaction_hash or ""):
            return SettlementService._failed_from_instruction(
                instruction,
                "The adapter reported CONFIRMED without a valid transaction hash.",
                transaction_hash=receipt.transaction_hash,
                block_number=receipt.block_number,
            )
        if receipt.block_number is None or int(receipt.block_number) <= 0:
            return SettlementService._failed_from_instruction(
                instruction,
                "The adapter reported CONFIRMED without a mined block number.",
                transaction_hash=receipt.transaction_hash,
            )
        try:
            if ensure_bytes32(receipt.commitment_hash, "commitment_hash") != (
                instruction.commitment_hash
            ):
                raise SettlementValidationError("commitment hash mismatch")
        except (SettlementValidationError, ValueError):
            return SettlementService._failed_from_instruction(
                instruction,
                "The receipt commitment hash does not match the submitted settlement.",
                transaction_hash=receipt.transaction_hash,
                block_number=receipt.block_number,
            )
        return receipt

    @staticmethod
    def _blocked(
        commitment_hash: str,
        error: str,
        *,
        instruction: SettlementInstruction | None = None,
    ) -> SettlementReceipt:
        return SettlementReceipt(
            status="BLOCKED",
            commitment_hash=commitment_hash or "",
            project_reference=instruction.project_reference if instruction else "",
            amount_millimes=instruction.amount_millimes if instruction else 0,
            settlement_reference=instruction.settlement_reference if instruction else "",
            approval_reference=instruction.approval_reference if instruction else "",
            confirmed_at=None,
            error=error,
            provenance="blockchain",
            mocked=False,
        )

    @staticmethod
    def _failed_from_instruction(
        instruction: SettlementInstruction,
        error: str,
        *,
        transaction_hash: str = "",
        block_number: int | None = None,
    ) -> SettlementReceipt:
        return SettlementReceipt(
            status="FAILED",
            commitment_hash=instruction.commitment_hash,
            transaction_hash=transaction_hash,
            block_number=block_number,
            project_reference=instruction.project_reference,
            amount_millimes=instruction.amount_millimes,
            settlement_reference=instruction.settlement_reference,
            approval_reference=instruction.approval_reference,
            confirmed_at=None,
            error=error,
            provenance="blockchain",
            mocked=False,
        )


def service_from_env(*, allow_duplicates: bool = False) -> SettlementService:
    """Build a service from ``WEB3_*`` environment variables."""

    from .client import LedgerClient

    return SettlementService(LedgerClient(), allow_duplicates=allow_duplicates)


__all__ = ["LedgerAdapter", "SettlementService", "service_from_env", "utc_now_iso"]
