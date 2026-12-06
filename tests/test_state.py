from __future__ import annotations

import pytest
from pydantic import ValidationError

from agent.baladiya.contracts import (
    AgentResult,
    ApprovalStatus,
    ParsedProposal,
    WorkflowStatus,
)
from agent.baladiya.state import initial_state


def test_initial_state_has_all_workflow_contract_fields():
    state = initial_state("thread-1", 21)
    assert state["thread_id"] == "thread-1"
    assert state["proposal_id"] == 21
    assert state["status"] == "RECEIVED"
    assert state["steps"] == []
    assert state["errors"] == []
    assert state["approval_status"] == "NOT_REQUIRED"


def test_parsed_proposal_rejects_invalid_language():
    with pytest.raises(ValidationError):
        ParsedProposal(
            proposal_id=21,
            language="english",  # type: ignore[arg-type]
            category="voirie",
            municipality_id="KAS",
            governorate="Kasserine",
            normalized_text="route",
            actionable=True,
        )


def test_parsed_proposal_rejects_negative_quantity():
    with pytest.raises(ValidationError):
        ParsedProposal(
            proposal_id=21,
            language="fr",
            category="voirie",
            municipality_id="KAS",
            governorate="Kasserine",
            normalized_text="route",
            quantity=-1,
            actionable=True,
        )


def test_agent_result_contract_round_trip():
    result = AgentResult(
        thread_id="baladiya-demo-001",
        proposal_id=21,
        status=WorkflowStatus.AWAITING_HUMAN_APPROVAL,
        current_step="policy_gate",
        cost_estimate_id=7,
        funding_allocation_id=4,
        anomaly_event_id=None,
        approval_required=True,
        approval_status=ApprovalStatus.PENDING,
        explanation="The proposed allocation requires municipal approval.",
    )
    payload = result.model_dump(mode="json")
    assert payload["status"] == "AWAITING_HUMAN_APPROVAL"
    assert payload["approval_status"] == "PENDING"
    assert payload["approval_required"] is True
    assert AgentResult.model_validate(payload).proposal_id == 21
