"""Commitment, reference and amount helpers.

Security note
-------------
The on-chain ``commitmentHash`` is a *salted SHA-256 commitment*. It is a
binding, hiding hash of an off-chain settlement payload. It is **not** a
zero-knowledge proof. A SHA-256 hash by itself proves nothing about residency,
eligibility or the validity of the underlying data; it only lets an auditor
detect later tampering. See ``docs/BLOCKCHAIN_PRIVACY.md``.
"""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from eth_utils import keccak

ZERO_BYTES32 = "0x" + "00" * 32
MILLIMES_PER_TND = 1000
MAX_PROJECT_REFERENCE_LENGTH = 64
_BYTES32_RE = re.compile(r"^0x[0-9a-fA-F]{64}$")
_PROJECT_REFERENCE_RE = re.compile(r"^[A-Za-z0-9._:/-]+$")


class CommitmentError(ValueError):
    """Raised when a commitment, reference or amount is malformed."""


def ensure_bytes32(value: str, field: str = "value") -> str:
    """Validate a 0x-prefixed 32-byte hex string and return it lower-cased."""

    if not isinstance(value, str):
        raise CommitmentError(f"{field} must be a hex string.")
    candidate = value.strip()
    if not _BYTES32_RE.match(candidate):
        raise CommitmentError(
            f"{field} must be exactly 32 bytes of hex (0x + 64 hex characters)."
        )
    if candidate.lower() == ZERO_BYTES32:
        raise CommitmentError(f"{field} must not be the zero bytes32 value.")
    return candidate.lower()


def canonical_json(payload: dict[str, Any]) -> str:
    """Deterministic canonical JSON used as the commitment witness."""

    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def sha256_hex(payload: str | bytes) -> str:
    data = payload.encode("utf-8") if isinstance(payload, str) else payload
    return "0x" + hashlib.sha256(data).hexdigest()


def keccak_hex(payload: str | bytes) -> str:
    data = payload.encode("utf-8") if isinstance(payload, str) else payload
    return "0x" + keccak(data).hex()


def validate_project_reference(value: str) -> str:
    """Validate the public project reference stored on-chain.

    Only a public code is allowed (letters, digits, ``-``, ``_``, ``.``, ``:``,
    ``/``). E-mail addresses, phone numbers, names and free-form personal data
    are rejected so they cannot accidentally be anchored on-chain.
    """

    if not isinstance(value, str):
        raise CommitmentError("project_reference must be a string.")
    candidate = value.strip()
    if not candidate:
        raise CommitmentError("project_reference must not be empty.")
    if len(candidate) > MAX_PROJECT_REFERENCE_LENGTH:
        raise CommitmentError(
            f"project_reference must be at most {MAX_PROJECT_REFERENCE_LENGTH} characters."
        )
    if "@" in candidate:
        raise CommitmentError(
            "project_reference must not contain e-mail addresses or personal data."
        )
    if not _PROJECT_REFERENCE_RE.match(candidate):
        raise CommitmentError(
            "project_reference may only contain letters, digits and - _ . : /."
        )
    return candidate


def amount_tnd_to_millimes(amount_tnd: float | str | Decimal) -> int:
    """Convert TND to integer millimes with half-up rounding.

    ``1 TND = 1000 millimes``. Floats are accepted only for JSON compatibility;
    the conversion goes through :class:`decimal.Decimal` so the result is
    deterministic.
    """

    try:
        amount = Decimal(str(amount_tnd))
    except (InvalidOperation, ValueError) as exc:
        raise CommitmentError("amount_tnd must be a finite number.") from exc
    if not amount.is_finite():
        raise CommitmentError("amount_tnd must be finite.")
    if amount <= 0:
        raise CommitmentError("amount_tnd must be greater than zero.")
    millimes = (amount * MILLIMES_PER_TND).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )
    if millimes <= 0:
        raise CommitmentError("amount_tnd is too small to represent in millimes.")
    return int(millimes)


def build_settlement_reference(
    thread_id: str,
    proposal_id: int,
    settlement_request_id: int | str,
) -> str:
    """Build a unique bytes32 settlement/tranche reference."""

    if not thread_id or not str(thread_id).strip():
        raise CommitmentError("thread_id is required for the settlement reference.")
    if int(proposal_id) <= 0:
        raise CommitmentError("proposal_id must be positive.")
    if str(settlement_request_id).strip() == "":
        raise CommitmentError("settlement_request_id is required.")
    witness = (
        f"baladiya-settlement-v1|{thread_id.strip()}|{int(proposal_id)}|"
        f"{str(settlement_request_id).strip()}"
    )
    return keccak_hex(witness)


def build_approval_reference(approval_id: int, approval_code: str = "") -> str:
    """Hash the human approval reference stored on-chain.

    The contract cannot verify the off-chain approval decision. It requires a
    non-zero reference, and the trusted backend/agent is responsible for only
    submitting records whose human approval is ``APPROVED``.
    """

    if approval_id <= 0 and not approval_code.strip():
        raise CommitmentError(
            "A positive approval_id or an approval_code is required."
        )
    witness = (
        f"baladiya-approval-v1|{int(approval_id)}|{approval_code.strip()}"
    )
    return keccak_hex(witness)


def build_policy_exempt_reference(settlement_reference: str) -> str:
    """Reference used when policy did not require human approval.

    The reference still binds the exemption to the specific settlement, so it
    is auditable and cannot be reused for another tranche.
    """

    settlement_reference = ensure_bytes32(
        settlement_reference, "settlement_reference"
    )
    return keccak_hex(f"baladiya-policy-exempt-v1|{settlement_reference}")


def build_commitment_hash(
    *,
    project_reference: str,
    settlement_reference: str,
    approval_reference: str,
    amount_millimes: int,
    salt: str = "",
) -> str:
    """Build the salted SHA-256 commitment anchored on-chain.

    The witness includes all public settlement fields plus an optional salt.
    It does not include citizen data. The salt should be kept off-chain by the
    backend when a hiding commitment is required; an empty salt still produces
    a deterministic integrity hash.
    """

    project_reference = validate_project_reference(project_reference)
    settlement_reference = ensure_bytes32(
        settlement_reference, "settlement_reference"
    )
    approval_reference = ensure_bytes32(
        approval_reference, "approval_reference"
    )
    if int(amount_millimes) <= 0:
        raise CommitmentError("amount_millimes must be greater than zero.")
    witness = canonical_json(
        {
            "domain": "baladiya-settlement-commitment-v1",
            "project_reference": project_reference,
            "settlement_reference": settlement_reference,
            "approval_reference": approval_reference,
            "amount_millimes": int(amount_millimes),
            "salt": str(salt),
        }
    )
    return sha256_hex(witness)
