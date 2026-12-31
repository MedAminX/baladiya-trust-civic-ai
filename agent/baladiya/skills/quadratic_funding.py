"""Skill 2 - ``QuadraticFundingMathSkill``.

Deterministic Quadratic Funding implementation.

Formula
-------
``raw_matching = (Σ sqrt(c_i))² - Σ c_i``

The canonical allocation is computed on integer millimes with ``math.isqrt``
(floor square root) so that the result is bit-for-bit reproducible and can be
mirrored by the Solidity contract.  An informative exact Decimal value is also
returned for explanations, but it is never used for the allocation.

Constraints validated here
--------------------------
* contributions must be finite, non-negative numbers;
* an optional per-contributor cap is applied *before* the formula;
* the global matching envelope caps the result (``capped`` flag);
* at most ``MAX_CONTRIBUTORS`` contributions per proposal.
"""

from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from typing import Any, Iterable, Mapping

from .base import BaseAgentSkill, SkillError

MONEY_QUANT = Decimal("0.001")  # one millime
MAX_CONTRIBUTORS = 10_000
MAX_CONTRIBUTION_TND = 1_000_000_000.0


def _to_millimes(value: Any, field: str) -> int:
    try:
        decimal_value = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise SkillError(f"{field} is not a valid number: {value!r}") from exc
    if not decimal_value.is_finite():
        raise SkillError(f"{field} must be finite.")
    if decimal_value < 0:
        raise SkillError(f"{field} must be >= 0.")
    if decimal_value > Decimal(str(MAX_CONTRIBUTION_TND)):
        raise SkillError(f"{field} exceeds the maximum allowed contribution.")
    millimes = int((decimal_value * 1000).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return millimes


def qf_raw_millimes(contributions_millimes: Iterable[int]) -> int:
    """Integer-square-root QF raw matching in millimes (never negative)."""

    values = [int(value) for value in contributions_millimes if int(value) > 0]
    if not values:
        return 0
    root_sum = sum(math.isqrt(value) for value in values)
    return max(0, root_sum * root_sum - sum(values))


def qf_exact_tnd(contributions_tnd: Iterable[float]) -> Decimal:
    """Exact QF value for human-readable explanations (Decimal, 6 places)."""

    values = [Decimal(str(value)) for value in contributions_tnd if Decimal(str(value)) > 0]
    if not values:
        return Decimal("0")
    with localcontext() as context:
        context.prec = 40
        root_sum = sum((value.sqrt() for value in values), Decimal("0"))
        exact = root_sum * root_sum - sum(values, Decimal("0"))
    return max(Decimal("0"), exact).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


class QuadraticFundingMathSkill(BaseAgentSkill):
    name = "QuadraticFundingMathSkill"
    version = "1.0.0"
    description = (
        "Validates contributions and computes reproducible Quadratic Funding "
        "allocations in integer millimes."
    )

    def execute(
        self,
        contributions_tnd: Iterable[float] | Mapping[str, float],
        envelope_tnd: float,
        contributor_cap_tnd: float | None = None,
        funding_round_id: int | None = None,
        proposal_id: int | None = None,
    ) -> dict[str, Any]:
        if isinstance(contributions_tnd, Mapping):
            raw_values = list(contributions_tnd.values())
            contributor_refs = [str(key) for key in contributions_tnd.keys()]
        else:
            raw_values = list(contributions_tnd)
            contributor_refs = [f"contributor-{index + 1}" for index in range(len(raw_values))]

        if len(raw_values) > MAX_CONTRIBUTORS:
            raise SkillError(f"At most {MAX_CONTRIBUTORS} contributors are supported.")
        envelope_millimes = _to_millimes(envelope_tnd, "envelope_tnd")
        cap_millimes = (
            _to_millimes(contributor_cap_tnd, "contributor_cap_tnd")
            if contributor_cap_tnd is not None
            else None
        )

        contributions_millimes: list[int] = []
        for index, value in enumerate(raw_values):
            millimes = _to_millimes(value, f"contributions_tnd[{index}]")
            if cap_millimes is not None:
                millimes = min(millimes, cap_millimes)
            contributions_millimes.append(millimes)

        raw_matching = qf_raw_millimes(contributions_millimes)
        matching = min(raw_matching, envelope_millimes)
        capped = raw_matching > envelope_millimes
        effective_tnd = [millimes / 1000 for millimes in contributions_millimes]
        exact = qf_exact_tnd(effective_tnd)

        return {
            "skill": self.name,
            "version": self.version,
            "funding_round_id": funding_round_id,
            "proposal_id": proposal_id,
            "contributions_tnd": effective_tnd,
            "contributor_refs": contributor_refs,
            "contributor_count": len(contributions_millimes),
            "total_contributed_tnd": round(sum(contributions_millimes) / 1000, 2),
            "raw_matching_millimes": raw_matching,
            "matching_millimes": matching,
            "matching_tnd": round(matching / 1000, 3),
            "raw_matching_tnd": round(raw_matching / 1000, 3),
            "exact_matching_tnd": float(exact),
            "envelope_tnd": round(envelope_millimes / 1000, 2),
            "envelope_millimes": envelope_millimes,
            "contributor_cap_tnd": (
                round(contributor_cap_tnd, 2) if contributor_cap_tnd is not None else None
            ),
            "capped": capped,
            "rounding": "integer-isqrt",
            "formula": "(sum(sqrt(c_i))^2 - sum(c_i)) in millimes, then min(envelope)",
            "reproducible": True,
        }

    def calculate_many(
        self,
        proposals: Iterable[tuple[int, Iterable[float] | Mapping[str, float]]],
        global_envelope_tnd: float,
        contributor_cap_tnd: float | None = None,
    ) -> list[dict[str, Any]]:
        """Compute several proposals and normalise them into one budget.

        Used when a municipality must split its matching envelope across
        competing projects.  The normalisation uses proportional integer
        allocation and distributes the remainder deterministically.
        """

        results = [
            self.execute(values, global_envelope_tnd, contributor_cap_tnd, proposal_id=proposal_id)
            for proposal_id, values in proposals
        ]
        total = sum(item["matching_millimes"] for item in results)
        budget = _to_millimes(global_envelope_tnd, "global_envelope_tnd")
        if total <= budget or total == 0:
            return results
        scaled = [item["matching_millimes"] * budget // total for item in results]
        remainder = budget - sum(scaled)
        order = sorted(
            range(len(results)),
            key=lambda index: results[index]["matching_millimes"],
            reverse=True,
        )
        for index in order[:remainder]:
            scaled[index] += 1
        for item, value in zip(results, scaled):
            item["matching_millimes"] = value
            item["matching_tnd"] = round(value / 1000, 3)
            item["normalised_to_global_envelope"] = True
        return results
