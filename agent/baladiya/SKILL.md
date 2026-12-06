# Baladiya-Trust Agent Skills

This file is the progressive-context summary for the three mandatory Track 4
Skills. Full documentation: `docs/SKILLS.md`.

## `DarjaProposalClustererSkill`

* File: `agent/baladiya/skills/darja_proposal_clusterer.py`
* Input: proposal text, municipality code, candidate list, threshold.
* Output: language, category, quantities, candidates, `auto_merge=false`.
* Rule: never merge automatically; similarity ≥ 0.85 requires validation.

## `QuadraticFundingMathSkill`

* File: `agent/baladiya/skills/quadratic_funding.py`
* Formula: `(Σ sqrt(c_i))² − Σ c_i`, integer millimes with `math.isqrt`.
* Caps: per contributor and funding-round envelope.
* Rule: deterministic; the LLM never computes the financial result.

## `ZKSoulboundResidencyVoterSkill`

* File: `agent/baladiya/skills/zk_soulbound_residency_voter.py`
* Scheme: salted SHA-256 Merkle membership + anti-replay nullifier.
* Output: `eligible`, `commitment`, `registry_root`, `merkle_path`,
  `nullifier`, `is_zero_knowledge=false`, caveat.
* Rule: this is **not** a real ZK proof; Student 4 must supply the circuit.
