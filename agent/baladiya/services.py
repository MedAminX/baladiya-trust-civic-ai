"""Deterministic Baladiya-Trust domain services.

These functions are shared by the LangGraph nodes and the FastMCP tools, so the
agent and the MCP server cannot disagree about a cost, a QF allocation or an
approval.  Every financial or ML value comes from here (or from the Skills),
never from the LLM.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from .contracts import (
    AnomalyResult,
    ApprovalStatus,
    BlockchainReceipt,
    BudgetContext,
    CostEstimate,
    DataProvenance,
    EligibilityResult,
    FundingRound,
    InspectionEvent,
    QuadraticFundingResult,
    Severity,
    SettlementRequest,
)
from .data_source import (
    ApprovalError,
    InMemoryRepository,
    MunicipalityNotFound,
    ProposalNotFound,
)
from .skills import (
    DarjaProposalClustererSkill,
    QuadraticFundingMathSkill,
    ZKSoulboundResidencyVoterSkill,
)


def _round_money(value: float) -> float:
    return round(float(value), 2)


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_proposal(repo: InMemoryRepository, proposal_id: int) -> dict[str, Any]:
    proposal = repo.get_proposal(proposal_id)
    if not proposal:
        raise ProposalNotFound(f"Proposal {proposal_id} was not found.")
    return proposal


def load_budget_context(
    repo: InMemoryRepository, proposal: dict[str, Any]
) -> BudgetContext:
    municipality = repo.get_municipality(proposal["municipality_id"])
    if not municipality:
        raise MunicipalityNotFound(
            f"Municipality {proposal['municipality_id']} was not found."
        )
    category = proposal.get("category") or "autre"
    envelope = repo.get_category_envelope(municipality["id"], category)
    annual = float(municipality["annual_budget_tnd"])
    committed = float(municipality["committed_tnd"])
    category_envelope = float(envelope.get("envelope_tnd", 0.0))
    category_committed = float(envelope.get("committed_tnd", 0.0))
    return BudgetContext(
        municipality_id=municipality["id"],
        municipality_name=municipality["name"],
        governorate=municipality["governorate"],
        fiscal_year=int(municipality["fiscal_year"]),
        annual_budget_tnd=_round_money(annual),
        committed_tnd=_round_money(committed),
        available_tnd=_round_money(max(0.0, annual - committed)),
        category=category,
        category_envelope_tnd=_round_money(category_envelope),
        category_committed_tnd=_round_money(category_committed),
        category_available_tnd=_round_money(
            max(0.0, category_envelope - category_committed)
        ),
        provenance=DataProvenance.FIXTURE,
    )


def estimate_cost(
    repo: InMemoryRepository,
    proposal: dict[str, Any],
    category: str | None = None,
    quantity: float | None = None,
    unit: str | None = None,
) -> CostEstimate:
    category = category or proposal.get("category") or "autre"
    rates = repo.get_cost_rates()
    rate = rates.get(category, rates["autre"])
    quantity = float(proposal.get("quantity", 0.0) if quantity is None else quantity)
    if quantity <= 0:
        raise ValueError("A strictly positive quantity is required for a cost estimate.")
    unit = unit or proposal.get("unit") or rate["unit"]
    municipality = repo.get_municipality(proposal["municipality_id"])
    if not municipality:
        raise MunicipalityNotFound("Unknown municipality.")
    regional_coefficient = float(municipality.get("regional_coefficient", 1.0))
    subtotal = quantity * float(rate["unit_cost_tnd"]) * regional_coefficient
    labour = subtotal * float(rate.get("labour_ratio", 0.0))
    total = subtotal + labour
    estimate = {
        "proposal_id": int(proposal["id"]),
        "category": category,
        "quantity": round(quantity, 2),
        "unit": unit,
        "unit_cost_tnd": float(rate["unit_cost_tnd"]),
        "regional_coefficient": regional_coefficient,
        "labour_tnd": _round_money(labour),
        "other_costs_tnd": 0.0,
        "total_tnd": _round_money(total),
        "formula": (
            "quantity * unit_cost * regional_coefficient "
            "+ labour_ratio * subtotal"
        ),
        "price_source": "Track 4 demo COST_RATES v1 (fixture)",
        "provenance": DataProvenance.FIXTURE.value,
        "created_at": _iso_now(),
    }
    saved = repo.save_cost_estimate(estimate)
    return CostEstimate.model_validate(saved)


def load_funding_round(repo: InMemoryRepository, proposal: dict[str, Any]) -> FundingRound:
    raw = repo.get_funding_round(proposal["municipality_id"])
    if not raw:
        raise ValueError(f"No funding round for {proposal['municipality_id']}.")
    return FundingRound.model_validate(raw)


def calculate_funding(
    repo: InMemoryRepository,
    proposal: dict[str, Any],
    skill: QuadraticFundingMathSkill | None = None,
    funding_round: FundingRound | None = None,
) -> QuadraticFundingResult:
    skill = skill or QuadraticFundingMathSkill()
    round_info = funding_round or load_funding_round(repo, proposal)
    contributions = repo.get_contributions(int(proposal["id"]))
    amounts = [float(item["amount_tnd"]) for item in contributions]
    result = skill.execute(
        amounts,
        envelope_tnd=round_info.matching_envelope_tnd,
        contributor_cap_tnd=round_info.contributor_cap_tnd,
        funding_round_id=round_info.id,
        proposal_id=int(proposal["id"]),
    )
    allocation = {
        "funding_round_id": round_info.id,
        "proposal_id": int(proposal["id"]),
        "contributions_tnd": result["contributions_tnd"],
        "contributor_count": result["contributor_count"],
        "total_contributed_tnd": result["total_contributed_tnd"],
        "raw_matching_millimes": result["raw_matching_millimes"],
        "matching_millimes": result["matching_millimes"],
        "matching_tnd": result["matching_tnd"],
        "envelope_tnd": result["envelope_tnd"],
        "capped": result["capped"],
        "formula": result["formula"],
        "rounding": result["rounding"],
        "provenance": DataProvenance.FIXTURE.value,
        "created_at": _iso_now(),
    }
    saved = repo.save_allocation(allocation)
    return QuadraticFundingResult.model_validate(saved)


def analyze_inspection(
    repo: InMemoryRepository, proposal: dict[str, Any]
) -> AnomalyResult:
    events_raw = repo.get_inspections(int(proposal["id"]))
    if not events_raw:
        return AnomalyResult(
            proposal_id=int(proposal["id"]),
            event_ids=[],
            is_anomaly=False,
            severity=Severity.LOW,
            anomaly_type="NO_INSPECTION",
            reasons=["No inspection event is available yet."],
            requires_approval=False,
            provenance=DataProvenance.FIXTURE,
            explanation="No inspection event was found for this proposal.",
        )
    events = [InspectionEvent.model_validate(event) for event in events_raw]
    latest = max(events, key=lambda event: event.id)
    severity_rank = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}
    worst = max(events, key=lambda event: severity_rank[event.severity.value])
    anomaly_events = [event for event in events if event.is_anomaly]
    requires_approval = worst.severity.value in {"HIGH", "CRITICAL"} or any(
        event.severity.value in {"HIGH", "CRITICAL"} for event in anomaly_events
    )
    explanation = (
        f"Latest inspection {latest.event_ref}: progress {latest.progress_pct}%, "
        f"disbursed {latest.disbursed_pct}%, lag {latest.lag_pct} points, "
        f"severity {latest.severity.value}."
    )
    if requires_approval:
        explanation += " A human approval is required before settlement."
    return AnomalyResult(
        proposal_id=int(proposal["id"]),
        event_ids=[event.id for event in events],
        latest_event_id=latest.id,
        is_anomaly=bool(anomaly_events),
        severity=worst.severity,
        anomaly_type=worst.anomaly_type,
        score=float(worst.model_score or worst.z_score),
        reasons=list(worst.reasons),
        requires_approval=requires_approval,
        provenance=DataProvenance.FIXTURE,
        explanation=explanation,
    )


def verify_eligibility(
    repo: InMemoryRepository,
    proposal: dict[str, Any],
    citizen_secret: str,
    skill: ZKSoulboundResidencyVoterSkill | None = None,
    used_nullifiers: list[str] | tuple[str, ...] = (),
    election_id: str = "BALADIYA-2026",
) -> EligibilityResult:
    skill = skill or ZKSoulboundResidencyVoterSkill()
    result = skill.execute(
        citizen_secret=citizen_secret,
        municipality_id=proposal["municipality_id"],
        proposal_id=int(proposal["id"]),
        registry_secrets=repo.get_registry_secrets(proposal["municipality_id"]),
        election_id=election_id,
        used_nullifiers=used_nullifiers,
    )
    return EligibilityResult(
        eligible=bool(result["eligible"]),
        proposal_id=int(proposal["id"]),
        municipality_id=proposal["municipality_id"],
        proof_type=result["proof_type"],
        is_zero_knowledge=bool(result["is_zero_knowledge"]),
        commitment=result["commitment"],
        nullifier=result["nullifier"],
        registry_root=result["registry_root"],
        merkle_path=[item["hash"] for item in result["merkle_path"]],
        nullifier_used=bool(result["nullifier_used"]),
        method=result["method"],
        caveat=result["caveat"],
        reason=result["reason"],
        provenance=DataProvenance.FIXTURE,
    )


def search_similar(
    repo: InMemoryRepository,
    text: str,
    municipality_code: str,
    threshold: float = 0.55,
    top_k: int = 5,
    proposal_id: int | None = None,
    skill: DarjaProposalClustererSkill | None = None,
) -> dict[str, Any]:
    skill = skill or DarjaProposalClustererSkill()
    return skill.execute(
        text=text,
        municipality_code=municipality_code,
        known_proposals=repo.list_proposals(municipality_code),
        threshold=threshold,
        top_k=top_k,
        proposal_id=proposal_id,
    )


def request_approval(
    repo: InMemoryRepository,
    thread_id: str,
    proposal: dict[str, Any],
    reason: str,
) -> dict[str, Any]:
    return repo.create_approval(thread_id, int(proposal["id"]), reason)


def decide_approval(
    repo: InMemoryRepository,
    approval_id: int,
    decision: str,
    approver_ref: str,
    comment: str = "",
) -> dict[str, Any]:
    try:
        return repo.decide_approval(approval_id, decision, approver_ref, comment)
    except ApprovalError:
        raise


def settlement_commitment(
    thread_id: str,
    proposal_id: int,
    amount_tnd: float,
    approval_id: int | None,
) -> str:
    body = json.dumps(
        {
            "thread_id": thread_id,
            "proposal_id": proposal_id,
            "amount_tnd": round(float(amount_tnd), 2),
            "approval_id": approval_id,
            "domain": "baladiya-settlement-v1",
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return "0x" + hashlib.sha256(body.encode("utf-8")).hexdigest()


def prepare_settlement_request(
    repo: InMemoryRepository,
    thread_id: str,
    proposal: dict[str, Any],
    amount_tnd: float,
    approval: dict[str, Any] | None,
    approval_required: bool,
    cost_estimate_id: int | None = None,
    funding_allocation_id: int | None = None,
) -> SettlementRequest:
    policy = repo.get_policy()
    threshold = float(policy.get("settlement_human_approval_threshold_tnd", 50_000.0))
    requires_approved = approval_required or float(amount_tnd) > threshold
    approval_status = (approval or {}).get("status", "NOT_REQUIRED")
    if requires_approved and approval_status != "APPROVED":
        raise ApprovalError(
            "Settlement is blocked: an APPROVED human decision is mandatory "
            f"(approval status={approval_status})."
        )
    approval_id = int(approval["id"]) if approval else 0
    settlement = {
        "thread_id": thread_id,
        "proposal_id": int(proposal["id"]),
        "approval_id": approval_id,
        "cost_estimate_id": cost_estimate_id,
        "funding_allocation_id": funding_allocation_id,
        "amount_tnd": _round_money(amount_tnd),
        "currency": "TND",
        "recipient_ref": f"municipality-treasury-{proposal['municipality_id']}",
        "status": "PREPARED",
        "commitment": settlement_commitment(
            thread_id, int(proposal["id"]), amount_tnd, approval_id or None
        ),
        "created_at": _iso_now(),
    }
    saved = repo.create_settlement(settlement)
    return SettlementRequest.model_validate(saved)


def record_receipt(
    repo: InMemoryRepository, receipt: BlockchainReceipt
) -> BlockchainReceipt:
    return BlockchainReceipt.model_validate(
        repo.save_receipt(receipt.model_dump(mode="json"))
    )
