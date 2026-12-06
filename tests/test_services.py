from __future__ import annotations

import pytest

from agent.baladiya.data_source import ApprovalError
from agent.baladiya.services import (
    analyze_inspection,
    calculate_funding,
    decide_approval,
    estimate_cost,
    load_budget_context,
    load_proposal,
    prepare_settlement_request,
    request_approval,
    verify_eligibility,
)


def test_budget_context_for_kasserine_voirie(repository):
    proposal = load_proposal(repository, 21)
    budget = load_budget_context(repository, proposal)
    assert budget.municipality_id == "KAS"
    assert budget.category == "voirie"
    assert budget.category_envelope_tnd == 300_000
    assert budget.category_committed_tnd == 52_000
    assert budget.category_available_tnd == 248_000
    assert budget.available_tnd == 650_000


def test_deterministic_cost_estimate_is_idempotent(repository):
    proposal = load_proposal(repository, 21)
    first = estimate_cost(repository, proposal)
    second = estimate_cost(repository, proposal)
    assert first.id == second.id
    assert first.total_tnd == 221_760.0
    assert first.total_tnd == pytest.approx(
        first.quantity * first.unit_cost_tnd * first.regional_coefficient
        + first.labour_tnd
    )


def test_quadratic_funding_uses_repository_contributions(repository):
    proposal = load_proposal(repository, 21)
    allocation = calculate_funding(repository, proposal)
    assert allocation.funding_round_id == 4
    assert allocation.contributor_count == 5
    assert allocation.raw_matching_millimes == 1_220_025
    assert allocation.matching_millimes == 1_220_025
    assert allocation.matching_tnd == 1220.025
    assert allocation.capped is False


def test_inspection_high_severity_requires_approval(repository):
    proposal = load_proposal(repository, 21)
    anomaly = analyze_inspection(repository, proposal)
    assert anomaly.is_anomaly is True
    assert anomaly.severity.value == "HIGH"
    assert anomaly.latest_event_id == 101
    assert anomaly.requires_approval is True
    assert any("23-point lag" in reason for reason in anomaly.reasons)


def test_clean_inspection_does_not_require_approval(repository):
    proposal = load_proposal(repository, 18)
    anomaly = analyze_inspection(repository, proposal)
    assert anomaly.is_anomaly is False
    assert anomaly.requires_approval is False


def test_eligibility_uses_merkle_commitment(repository):
    proposal = load_proposal(repository, 21)
    result = verify_eligibility(
        repository,
        proposal,
        citizen_secret="fixture-citizen-secret-kas-001",
    )
    assert result.eligible is True
    assert result.is_zero_knowledge is False
    assert result.proof_type.value == "salted-sha256-merkle-membership"
    assert result.caveat


def test_approval_workflow_and_conflict(repository):
    proposal = load_proposal(repository, 21)
    approval = request_approval(repository, "thread-a", proposal, "Anomaly HIGH")
    assert approval["status"] == "PENDING"
    decided = decide_approval(repository, approval["id"], "APPROVED", "auditor-1")
    assert decided["status"] == "APPROVED"
    # Same decision is idempotent.
    again = decide_approval(repository, approval["id"], "APPROVED", "auditor-1")
    assert again["status"] == "APPROVED"
    with pytest.raises(ApprovalError):
        decide_approval(repository, approval["id"], "REJECTED", "auditor-2")


def test_settlement_is_blocked_without_approval(repository):
    proposal = load_proposal(repository, 21)
    approval = request_approval(repository, "thread-b", proposal, "Anomaly HIGH")
    with pytest.raises(ApprovalError):
        prepare_settlement_request(
            repository,
            thread_id="thread-b",
            proposal=proposal,
            amount_tnd=1220.025,
            approval=approval,
            approval_required=True,
        )
    assert repository.get_record("thread-b") is None


def test_settlement_prepared_after_approval(repository):
    proposal = load_proposal(repository, 21)
    approval = request_approval(repository, "thread-c", proposal, "Anomaly HIGH")
    decide_approval(repository, approval["id"], "APPROVED", "auditor-1")
    request = prepare_settlement_request(
        repository,
        thread_id="thread-c",
        proposal=proposal,
        amount_tnd=1220.025,
        approval=repository.get_approval(approval["id"]),
        approval_required=True,
        cost_estimate_id=1,
        funding_allocation_id=1,
    )
    assert request.status == "PREPARED"
    assert request.commitment.startswith("0x")
    assert request.approval_id == approval["id"]
