"""Typed state carried by the LangGraph ``StateGraph``."""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class AgentState(TypedDict, total=False):
    # Identity / input
    thread_id: str
    proposal_id: int
    proposal_text: str
    proposal_source: str
    municipality_id: str
    citizen_secret: str

    # Parsed proposal
    language: str
    category: str
    zone: str
    quantities: dict[str, Any]
    parsed_proposal: dict[str, Any]
    llm_provider: str
    llm_model: str
    llm_is_mock: bool
    llm_warnings: list[str]

    # Clarification loop
    requires_clarification: bool
    clarification_question: str
    clarification_attempts: int
    clarification_response: str
    max_clarification_attempts: int

    # Similarity
    similar_candidates: list[dict[str, Any]]
    candidate_duplicate: bool

    # Budget / deterministic estimates
    budget_context: dict[str, Any]
    cost_estimate_id: int
    cost_estimate: dict[str, Any]
    budget_exceeded: bool

    # Quadratic Funding
    funding_round_id: int
    funding_allocation_id: int
    funding_allocation: dict[str, Any]

    # ML / inspections
    inspection_event_ids: list[int]
    anomaly_result: dict[str, Any]
    anomaly_event_id: int | None

    # Eligibility / privacy
    eligibility_status: dict[str, Any]
    eligibility_verified: bool

    # Human approval
    approval_required: bool
    approval_reason: str
    approval_id: int | None
    approval_status: str
    approval_decision: str
    approver_ref: str

    # Settlement / blockchain
    settlement_request_id: int
    settlement_request: dict[str, Any]
    blockchain_receipt: dict[str, Any]
    settlement_status: str

    # Workflow bookkeeping
    status: str
    current_step: str
    explanation: str
    final_result: dict[str, Any]
    started_at: str
    updated_at: str

    # Accumulating collections (reducers)
    steps: Annotated[list[dict[str, Any]], operator.add]
    errors: Annotated[list[dict[str, Any]], operator.add]
    warnings: Annotated[list[str], operator.add]
    mocked_components: Annotated[list[str], operator.add]


def initial_state(
    thread_id: str,
    proposal_id: int,
    proposal_text: str = "",
    municipality_id: str = "",
    proposal_source: str = "dashboard",
    clarification_response: str = "",
    citizen_secret: str = "",
    max_clarification_attempts: int = 2,
) -> AgentState:
    from .contracts import utc_now_iso

    return {
        "thread_id": thread_id,
        "proposal_id": int(proposal_id),
        "proposal_text": proposal_text,
        "proposal_source": proposal_source,
        "municipality_id": municipality_id,
        "clarification_response": clarification_response,
        "citizen_secret": citizen_secret,
        "quantities": {},
        "similar_candidates": [],
        "inspection_event_ids": [],
        "eligibility_verified": False,
        "approval_required": False,
        "approval_status": "NOT_REQUIRED",
        "clarification_attempts": 0,
        "max_clarification_attempts": max(1, int(max_clarification_attempts)),
        "steps": [],
        "errors": [],
        "warnings": [],
        "mocked_components": [],
        "started_at": utc_now_iso(),
        "updated_at": utc_now_iso(),
        "status": "RECEIVED",
        "current_step": "start",
    }
