from decimal import Decimal, ROUND_HALF_UP
import hashlib
import math
import uuid
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import (
    AgentLoopExecution,
    AnomalyAndForecastEvent,
    CostEstimate,
    FundingAllocation,
    FundingRound,
    HumanApproval,
    InspectionEvent,
    ProjectMilestone,
    PublicWorkProject,
    PublicWorkProposal,
    QuadraticVote,
    SettlementTranche,
    StakeholderUser,
)


def compute_residency_commitment(user_id: int, municipality_code: str, salt: str) -> str:
    """
    Computes a salted SHA-256 residency eligibility commitment hash.
    Never stores or transmits raw citizen IDs (CIN) or private addresses.
    """
    raw = f"{user_id}:{municipality_code}:{salt}".encode("utf-8")
    return "0x" + hashlib.sha256(raw).hexdigest()


@transaction.atomic
def recalculate_cost_estimate(estimate: CostEstimate) -> CostEstimate:
    """
    Deterministic cost estimation engine based on CostEstimateLine items.
    LLM never invents prices or performs arithmetic.
    """
    lines = list(estimate.lines.all())
    materials_sum = sum((line.line_total_tnd for line in lines), Decimal("0.000"))
    estimate.materials_subtotal_tnd = materials_sum.quantize(
        Decimal("0.001"), rounding=ROUND_HALF_UP
    )
    base_cost = (
        estimate.materials_subtotal_tnd
        + estimate.labor_cost_tnd
        + estimate.other_justified_costs_tnd
    )
    contingency_multiplier = Decimal("1.00") + (estimate.contingency_pct / Decimal("100.00"))
    estimate.total_estimated_tnd = (base_cost * contingency_multiplier).quantize(
        Decimal("0.001"), rounding=ROUND_HALF_UP
    )
    estimate.save(update_fields=["materials_subtotal_tnd", "total_estimated_tnd"])

    proposal = estimate.proposal
    if proposal.status in (PublicWorkProposal.Status.SUBMITTED, PublicWorkProposal.Status.CLUSTERED):
        proposal.status = PublicWorkProposal.Status.ESTIMATED
        proposal.save(update_fields=["status", "updated_at"])

    return estimate


@transaction.atomic
def cast_quadratic_vote(
    *,
    funding_round: FundingRound,
    proposal: PublicWorkProposal,
    voter: StakeholderUser,
    contribution_tnd: Decimal,
    voter_eligibility_commitment: str = "",
) -> QuadraticVote:
    """
    Validates voting constraints and computes deterministic quadratic vote weight: sqrt(contribution).
    """
    if funding_round.status != FundingRound.Status.OPEN:
        raise ValidationError({"funding_round": "This funding round is not open for voting."})

    if proposal.municipality_id != funding_round.municipality_id:
        raise ValidationError({"proposal": "Proposal does not belong to the funding round's municipality."})

    if contribution_tnd < Decimal("1.000"):
        raise ValidationError({"contribution_tnd": "Minimum contribution is 1.000 TND."})

    if contribution_tnd > funding_round.max_contribution_per_voter_tnd:
        raise ValidationError(
            {
                "contribution_tnd": (
                    f"Contribution cannot exceed {funding_round.max_contribution_per_voter_tnd} TND."
                )
            }
        )

    weight = Decimal(str(math.sqrt(float(contribution_tnd)))).quantize(
        Decimal("0.000001"), rounding=ROUND_HALF_UP
    )
    commitment = voter_eligibility_commitment or voter.residency_commitment_hash or compute_residency_commitment(
        voter.id, funding_round.municipality.code, uuid.uuid4().hex
    )

    vote, created = QuadraticVote.objects.update_or_create(
        funding_round=funding_round,
        proposal=proposal,
        voter=voter,
        defaults={
            "contribution_tnd": contribution_tnd,
            "vote_weight": weight,
            "voter_eligibility_commitment": commitment,
            "is_valid": True,
        },
    )

    if proposal.status == PublicWorkProposal.Status.ESTIMATED:
        proposal.status = PublicWorkProposal.Status.IN_FUNDING
        proposal.save(update_fields=["status", "updated_at"])

    return vote


@transaction.atomic
def calculate_quadratic_funding_allocations(funding_round: FundingRound) -> list[FundingAllocation]:
    """
    Deterministic Quadratic Funding formula:
    For each proposal p:
      qf_score_p = (sum_{v in V_p} sqrt(contribution_v))^2
      matched_p  = matching_pool * (qf_score_p / sum_q qf_score_q)
    """
    valid_votes = QuadraticVote.objects.filter(
        funding_round=funding_round, is_valid=True
    ).select_related("proposal")

    by_proposal: dict[int, dict] = {}
    for vote in valid_votes:
        entry = by_proposal.setdefault(
            vote.proposal_id,
            {
                "proposal": vote.proposal,
                "direct": Decimal("0.000"),
                "sqrt_sum": Decimal("0.000000"),
                "voters": set(),
            },
        )
        entry["direct"] += vote.contribution_tnd
        entry["sqrt_sum"] += vote.vote_weight
        entry["voters"].add(vote.voter_id)

    if not by_proposal:
        return []

    qf_scores: dict[int, Decimal] = {}
    total_qf_score = Decimal("0.000000")
    for pid, data in by_proposal.items():
        score = (data["sqrt_sum"] ** 2).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        qf_scores[pid] = score
        total_qf_score += score

    pool = funding_round.matching_pool_tnd
    allocations: list[FundingAllocation] = []

    for pid, data in by_proposal.items():
        if total_qf_score > 0:
            share_ratio = qf_scores[pid] / total_qf_score
            matched = (pool * share_ratio).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
            share_pct = round(float(share_ratio * Decimal("100.0")), 2)
        else:
            matched = Decimal("0.000")
            share_pct = 0.0

        direct = data["direct"].quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
        total_alloc = (direct + matched).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)

        alloc, _ = FundingAllocation.objects.update_or_create(
            funding_round=funding_round,
            proposal=data["proposal"],
            defaults={
                "unique_voters_count": len(data["voters"]),
                "direct_contributions_tnd": direct,
                "quadratic_match_tnd": matched,
                "total_allocated_tnd": total_alloc,
                "matching_share_pct": share_pct,
            },
        )
        allocations.append(alloc)

    allocations.sort(key=lambda a: a.total_allocated_tnd, reverse=True)
    for idx, alloc in enumerate(allocations, start=1):
        alloc.rank = idx
        alloc.is_selected = idx == 1 or alloc.total_allocated_tnd > Decimal("0.000")
        alloc.save(update_fields=["rank", "is_selected"])

    return allocations


def evaluate_inspection_deterministic_rules(inspection: InspectionEvent) -> dict:
    """
    Deterministic baseline rule check for Track 4 public works inspections.
    Used when an inspection is ingested over REST and ML service hasn't pushed a score yet.
    """
    reasons: list[str] = []
    progress_gap = inspection.expected_progress_pct - inspection.reported_progress_pct
    if progress_gap > 20.0:
        reasons.append("progress_gap_exceeds_threshold")

    if inspection.disbursed_amount > (inspection.completed_work_value * Decimal("1.20")):
        reasons.append("disbursed_amount_exceeds_completed_work_value")

    is_anomaly = len(reasons) > 0
    score = min(0.99, round(max(0.05, (progress_gap / 100.0) + (0.35 if is_anomaly else 0.0)), 2))
    if score >= 0.85:
        severity = AnomalyAndForecastEvent.Severity.CRITICAL
    elif score >= 0.65:
        severity = AnomalyAndForecastEvent.Severity.HIGH
    elif score >= 0.35:
        severity = AnomalyAndForecastEvent.Severity.MEDIUM
    else:
        severity = AnomalyAndForecastEvent.Severity.LOW

    return {
        "is_anomaly": is_anomaly,
        "anomaly_score": score,
        "severity": severity,
        "reasons": reasons,
        "model_version": "baladiya-rule-baseline-v1",
    }


@transaction.atomic
def ingest_inspection_event(inspection: InspectionEvent) -> InspectionEvent:
    """
    Updates project/milestone progress and creates a baseline anomaly check if none exists.
    """
    if inspection.milestone:
        milestone = inspection.milestone
        milestone.actual_progress_pct = inspection.reported_progress_pct
        if inspection.reported_progress_pct >= 100.0:
            milestone.status = ProjectMilestone.Status.COMPLETED
            milestone.completed_at = timezone.now()
        elif inspection.reported_progress_pct > 0:
            milestone.status = ProjectMilestone.Status.IN_PROGRESS
        milestone.save(update_fields=["actual_progress_pct", "status", "completed_at"])

    project = inspection.project
    project.overall_progress_pct = max(project.overall_progress_pct, inspection.reported_progress_pct)
    project.total_disbursed_tnd = max(project.total_disbursed_tnd, inspection.disbursed_amount)
    if project.status == PublicWorkProject.Status.PLANNED and inspection.reported_progress_pct > 0:
        project.status = PublicWorkProject.Status.IN_PROGRESS
    project.save(update_fields=["overall_progress_pct", "total_disbursed_tnd", "status", "updated_at"])

    rule_eval = evaluate_inspection_deterministic_rules(inspection)
    if rule_eval["is_anomaly"]:
        AnomalyAndForecastEvent.objects.update_or_create(
            inspection_event=inspection,
            defaults={
                "project": project,
                "is_anomaly": rule_eval["is_anomaly"],
                "anomaly_score": rule_eval["anomaly_score"],
                "severity": rule_eval["severity"],
                "reasons": rule_eval["reasons"],
                "model_version": rule_eval["model_version"],
            },
        )
        project.status = PublicWorkProject.Status.PAUSED_ANOMALY
        project.save(update_fields=["status", "updated_at"])

    return inspection


@transaction.atomic
def process_human_approval(
    *,
    approval: HumanApproval,
    reviewer: StakeholderUser,
    decision: str,
    reviewer_notes: str = "",
) -> HumanApproval:
    """
    Enforces human-in-the-loop gate for sensitive financial actions.
    """
    if approval.status != HumanApproval.Status.PENDING:
        raise ValidationError({"status": "This approval request has already been reviewed."})

    if decision not in (HumanApproval.Status.APPROVED, HumanApproval.Status.REJECTED):
        raise ValidationError({"decision": "Decision must be APPROVED or REJECTED."})

    approval.status = decision
    approval.reviewed_by = reviewer
    approval.reviewer_notes = reviewer_notes
    approval.reviewed_at = timezone.now()
    approval.save(update_fields=["status", "reviewed_by", "reviewer_notes", "reviewed_at"])

    if approval.settlement_tranche:
        tranche = approval.settlement_tranche
        tranche.status = (
            SettlementTranche.Status.APPROVED
            if decision == HumanApproval.Status.APPROVED
            else SettlementTranche.Status.REJECTED
        )
        tranche.save(update_fields=["status"])

    if approval.proposal and approval.action_type == HumanApproval.ActionType.PROPOSAL_BUDGET_APPROVAL:
        approval.proposal.status = (
            PublicWorkProposal.Status.APPROVED
            if decision == HumanApproval.Status.APPROVED
            else PublicWorkProposal.Status.REJECTED
        )
        approval.proposal.save(update_fields=["status", "updated_at"])

    if approval.agent_execution:
        agent_exec = approval.agent_execution
        agent_exec.status = (
            AgentLoopExecution.Status.APPROVED
            if decision == HumanApproval.Status.APPROVED
            else AgentLoopExecution.Status.REJECTED
        )
        agent_exec.approval_required = False
        agent_exec.save(update_fields=["status", "approval_required", "updated_at"])

    return approval