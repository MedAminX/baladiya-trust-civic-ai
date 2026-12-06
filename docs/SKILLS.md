# The three mandatory Track 4 Skills

All Skills live in `agent/baladiya/skills/`, are importable without Django and
have focused pytest coverage. They return plain JSON-serialisable dictionaries.

---

## 1. `DarjaProposalClustererSkill`

**File:** `darja_proposal_clusterer.py`

* Lower-cases and strips accents; transliterates Arabizi digits
  (`9→q, 7→h, 3→a, 5→kh, 2→a, 8→gh, 4→r`).
* Detects `derja`, `fr`, `mixed` or `unknown`.
* Classifies public-works categories: `voirie`, `education`, `eclairage`,
  `dechets`, `eau`, `espace_public`, `autre`.
* Extracts explicit quantities/units (`500 m2`, `40 lampadaires`, `6 sites`).
* Ranks candidates with a blend of trigram Jaccard, token overlap and sequence
  similarity.
* **Never merges automatically:** `auto_merge=false` and
  `requires_validation=true` when candidates exist. The workflow marks a
  similarity ≥ 0.85 as requiring human validation.

```python
DarjaProposalClustererSkill().execute(
    "N7ebbou nsallhou tari9 el madrasa",
    municipality_code="KAS",
    known_proposals=[...],
    threshold=0.55,
)
```

---

## 2. `QuadraticFundingMathSkill`

**File:** `quadratic_funding.py`

Deterministic formula:

```
raw_matching = (Σ sqrt(c_i))² − Σ c_i
matching     = min(raw_matching, envelope)
```

The canonical allocation uses **integer millimes with `math.isqrt`** (floor
square root), which is reproducible and mirrors an integer Solidity
implementation. The exact Decimal value is returned only for explanations.

Validated constraints: non-negative finite contributions, maximum 10 000
contributors, optional per-contributor cap applied before the formula, envelope
cap, all money converted to integer millimes with half-up rounding.

Documented edge cases (covered by tests):

| Inputs | Result |
| :--- | :--- |
| `[1, 1, 1]` TND, envelope 100 | `5649` millimes (`exact_matching_tnd = 6.0`) |
| `[3]` TND | `0` millimes |
| `[1, 1, 1]`, envelope 5 | `5000` millimes, `capped=true` |
| `[100, 100]`, cap 50 | `98916` millimes |
| negative / NaN / negative envelope | `SkillError` |

The LLM never calculates this result.

---

## 3. `ZKSoulboundResidencyVoterSkill`

**File:** `zk_soulbound_residency_voter.py`

* Builds salted SHA-256 leaves:
  `sha256("baladiya-residency-v1|leaf|municipality|secret")`.
* Builds a Merkle tree and a membership path.
* Derives a nullifier:
  `sha256("...|nullifier|election|proposal|secret")`.
* Detects replay by checking already-used nullifiers.
* Returns `commitment`, `registry_root`, `merkle_path`, `nullifier`,
  `eligible`, `reason` and a caveat.
* **Never returns the citizen secret.**

> **Important:** this is a commitment-based Merkle membership proof, **not** a
> zk-SNARK/zk-STARK. `is_zero_knowledge` is always `false` and the caveat is
> included in every result. Student 4 must replace the commitment scheme with
> the agreed circuit before the project claims zero-knowledge privacy.

---

## Running the Skill tests

```bash
pytest tests/test_skills.py -q
```
