"""Legacy compatibility shim for the starter's "ZK" Web3 client.

The original starter file computed a salted SHA-256 hash, labelled it
"zero-knowledge", and — when Anvil was unreachable — returned a *fabricated*
transaction hash while claiming a simulated network. Both behaviours were
misleading and unsafe.

This module now:

* computes only an honest **salted SHA-256 commitment** (never a ZK proof);
* never fabricates a transaction hash;
* delegates real settlement anchoring to :mod:`web3_service`.

New code should use ``web3_service.SettlementService``. This file exists only
so that any external import of the old names fails loudly instead of silently
pretending that a settlement happened.
"""

from __future__ import annotations

import hashlib
import warnings

DOMAIN = "tunisovereign-legacy-quota-commitment-v1"


def build_salted_commitment(
    node_code: str,
    approved_units: float,
    max_quota: float,
    salt: str = "",
) -> str:
    """Return a salted SHA-256 commitment for the legacy quota witness.

    This is a commitment, **not** a zero-knowledge proof. A real range proof
    would require a circuit, proving/verification keys and a verifier contract,
    none of which exist in this project.
    """

    if not node_code.strip():
        raise ValueError("node_code is required.")
    if approved_units < 0 or max_quota < 0:
        raise ValueError("approved_units and max_quota must be non-negative.")
    if approved_units > max_quota:
        raise ValueError(
            f"Range constraint violated: approved_units ({approved_units}) > "
            f"max_quota ({max_quota})"
        )
    witness = (
        f"{DOMAIN}|{node_code.strip()}|{float(approved_units):.2f}|"
        f"{float(max_quota):.2f}|{salt}"
    )
    return "0x" + hashlib.sha256(witness.encode("utf-8")).hexdigest()


def build_zk_salted_commitment(
    node_code: str,
    approved_units: float,
    max_quota: float,
    salt: str = "tunisovereign-zk-2026",
) -> str:
    """Deprecated name kept for compatibility. It is **not** zero-knowledge."""

    warnings.warn(
        "build_zk_salted_commitment() returns a salted SHA-256 commitment, not "
        "a zero-knowledge proof. Use build_salted_commitment() or "
        "web3_service.commitments.build_commitment_hash().",
        DeprecationWarning,
        stacklevel=2,
    )
    return build_salted_commitment(node_code, approved_units, max_quota, salt)


def anchor_commitment_on_anvil(
    node_code: str,
    governorate: str,
    agent_thread_id: str,
    approved_units: float,
    max_quota: float,
) -> dict:
    """Refuse the legacy call instead of fabricating a blockchain receipt.

    The current ``TuniSovereignLedger`` anchors approved *settlement* records
    (commitment, references, project code, amount) and has no quota function.
    Use ``web3_service.SettlementService.settle()`` with a real settlement
    request.
    """

    raise NotImplementedError(
        "anchor_commitment_on_anvil() is retired: it used to fabricate a tx hash "
        "when Anvil was offline. Use web3_service.SettlementService with a real "
        "SettlementRequest; a receipt is returned only after a mined, verified "
        "transaction. A salted SHA-256 commitment is not a zero-knowledge proof."
    )


if __name__ == "__main__":
    commitment = build_salted_commitment(
        node_code="KAS-SBEITLA-PLOT-04",
        approved_units=3150.0,
        max_quota=4200.0,
        salt="demo-only-salt",
    )
    print("Salted SHA-256 commitment (NOT a zero-knowledge proof):", commitment)
