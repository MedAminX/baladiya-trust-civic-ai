"""Skill 3 - ``ZKSoulboundResidencyVoterSkill``.

This is a **commitment-based Merkle membership proof**, not a zk-SNARK/zk-STARK.
The API and documentation always report ``is_zero_knowledge = False`` and a
caveat so that nobody can mistake it for a real zero-knowledge proof.

Privacy properties implemented
------------------------------
* the citizen secret never leaves the skill/backend boundary;
* the public payload contains only salted hashes, the Merkle path, the root and
  a nullifier;
* the nullifier is deterministic per ``(secret, proposal, election)`` and can be
  checked against already-used nullifiers to prevent double voting;
* the registry is rebuilt from salted leaves, so the same secret produces a
  different leaf in another municipality.

Student 4 (blockchain) can replace ``_leaf``/``_nullifier`` with the agreed
commitment scheme without changing the structured result.
"""

from __future__ import annotations

import hashlib
from typing import Any, Iterable

from .base import BaseAgentSkill, SkillError

DOMAIN = "baladiya-residency-v1"


def _sha256_hex(value: str) -> str:
    return "0x" + hashlib.sha256(value.encode("utf-8")).hexdigest()


def _leaf(secret: str, municipality_id: str) -> str:
    if not secret:
        raise SkillError("A citizen secret is required for the residency proof.")
    if not municipality_id:
        raise SkillError("A municipality ID is required for the residency proof.")
    return _sha256_hex(f"{DOMAIN}|leaf|{municipality_id}|{secret}")


def _nullifier(secret: str, proposal_id: int, election_id: str) -> str:
    return _sha256_hex(f"{DOMAIN}|nullifier|{election_id}|{proposal_id}|{secret}")


def _hash_pair(left: str, right: str) -> str:
    return _sha256_hex(f"{DOMAIN}|node|{left}|{right}")


def build_merkle_levels(leaves: list[str]) -> list[list[str]]:
    if not leaves:
        raise SkillError("The residency registry cannot be empty.")
    levels = [list(leaves)]
    current = list(leaves)
    while len(current) > 1:
        if len(current) % 2:
            current = current + [current[-1]]
        current = [
            _hash_pair(current[index], current[index + 1])
            for index in range(0, len(current), 2)
        ]
        levels.append(current)
    return levels


def merkle_root(leaves: list[str]) -> str:
    return build_merkle_levels(leaves)[-1][0]


def merkle_proof(levels: list[list[str]], leaf_index: int) -> list[dict[str, str]]:
    proof: list[dict[str, str]] = []
    index = leaf_index
    for level in levels[:-1]:
        sibling_index = index + 1 if index % 2 == 0 else index - 1
        sibling = level[sibling_index] if sibling_index < len(level) else level[index]
        side = "right" if index % 2 == 0 else "left"
        proof.append({"side": side, "hash": sibling})
        index //= 2
    return proof


def verify_merkle_proof(leaf: str, proof: Iterable[dict[str, str]], root: str) -> bool:
    current = leaf
    for item in proof:
        side = item.get("side")
        sibling = item.get("hash", "")
        if side == "right":
            current = _hash_pair(current, sibling)
        elif side == "left":
            current = _hash_pair(sibling, current)
        else:
            return False
    return current == root


class ZKSoulboundResidencyVoterSkill(BaseAgentSkill):
    name = "ZKSoulboundResidencyVoterSkill"
    version = "1.0.0"
    description = (
        "Verifies municipal residency with a salted Merkle commitment and an "
        "anti-replay nullifier. Not a zero-knowledge proof."
    )

    def execute(
        self,
        citizen_secret: str,
        municipality_id: str,
        proposal_id: int,
        registry_secrets: Iterable[str],
        election_id: str = "BALADIYA-2026",
        used_nullifiers: Iterable[str] = (),
    ) -> dict[str, Any]:
        if not isinstance(proposal_id, int) or proposal_id <= 0:
            raise SkillError("proposal_id must be a positive integer.")
        if not election_id:
            raise SkillError("election_id is required.")
        registry = [str(secret) for secret in registry_secrets if str(secret).strip()]
        if not registry:
            raise SkillError("The residency registry cannot be empty.")

        leaves = [_leaf(secret, municipality_id) for secret in registry]
        levels = build_merkle_levels(leaves)
        root = levels[-1][0]
        commitment = _leaf(citizen_secret, municipality_id)
        nullifier = _nullifier(citizen_secret, proposal_id, election_id)
        used = {str(value) for value in used_nullifiers}
        nullifier_used = nullifier in used

        try:
            leaf_index = leaves.index(commitment)
        except ValueError:
            return {
                "skill": self.name,
                "version": self.version,
                "eligible": False,
                "proposal_id": proposal_id,
                "municipality_id": municipality_id,
                "proof_type": "salted-sha256-merkle-membership",
                "is_zero_knowledge": False,
                "commitment": commitment,
                "nullifier": nullifier,
                "registry_root": root,
                "merkle_path": [],
                "nullifier_used": nullifier_used,
                "method": "merkle-membership",
                "caveat": self.CAVEAT,
                "reason": "RESIDENCY_NOT_IN_REGISTRY",
                "provenance": "fixture",
            }

        proof = merkle_proof(levels, leaf_index)
        verified = verify_merkle_proof(commitment, proof, root)
        eligible = verified and not nullifier_used
        reason = (
            "OK"
            if eligible
            else ("NULLIFIER_REPLAY" if nullifier_used else "INVALID_MERKLE_PROOF")
        )
        return {
            "skill": self.name,
            "version": self.version,
            "eligible": eligible,
            "proposal_id": proposal_id,
            "municipality_id": municipality_id,
            "proof_type": "salted-sha256-merkle-membership",
            "is_zero_knowledge": False,
            "commitment": commitment,
            "nullifier": nullifier,
            "registry_root": root,
            "merkle_path": proof,
            "leaf_index": leaf_index,
            "registry_size": len(registry),
            "nullifier_used": nullifier_used,
            "method": "merkle-membership",
            "caveat": self.CAVEAT,
            "reason": reason,
            "provenance": "fixture",
        }

    CAVEAT = (
        "This is a salted SHA-256 Merkle membership commitment, not a zk-SNARK "
        "or zk-STARK proof. It hides the secret but does not provide full "
        "zero-knowledge guarantees; a real circuit must be supplied by Student 4."
    )
