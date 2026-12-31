from __future__ import annotations

from agent.baladiya.nodes import build_nodes


def _run_until(nodes, state, names):
    for name in names:
        updates = nodes[name](state)
        state.update(updates)
        # reducer fields are appended manually in this unit test
        for key in ("steps", "errors", "warnings", "mocked_components"):
            if key in updates and isinstance(updates[key], list):
                state[key] = list(state.get(key, [])) + updates[key]
    return state


def test_parse_node_populates_typed_fields(services):
    nodes = build_nodes(services)
    state = {"thread_id": "t-parse", "proposal_id": 21, "steps": [], "errors": [], "warnings": []}
    updates = nodes["parse_proposal"](state)
    assert updates["status"] == "PARSED"
    assert updates["category"] == "voirie"
    assert updates["language"] == "derja"
    assert updates["llm_provider"] == "mock"
    assert updates["llm_is_mock"] is True
    assert updates["parsed_proposal"]["summary_fr"]


def test_parse_node_detects_invalid_proposal(services):
    nodes = build_nodes(services)
    updates = nodes["parse_proposal"](
        {"thread_id": "t-invalid", "proposal_id": 9999, "steps": [], "errors": []}
    )
    assert updates["status"] == "INVALID_PROPOSAL"
    assert updates["errors"][0]["code"] == "PROPOSAL_NOT_FOUND"


def test_parse_node_requests_clarification_when_quantity_missing(services):
    nodes = build_nodes(services)
    updates = nodes["parse_proposal"](
        {"thread_id": "t-clarify", "proposal_id": 24, "steps": [], "errors": [], "warnings": []}
    )
    assert updates["status"] == "NEEDS_CLARIFICATION"
    assert updates["requires_clarification"] is True
    assert "quantité" in updates["clarification_question"]


def test_parse_clarify_retry_extracts_quantity(services):
    nodes = build_nodes(services)
    state = {
        "thread_id": "t-clarify-2",
        "proposal_id": 24,
        "proposal_text": "",
        "clarification_response": "500 m2 devant l'école",
        "clarification_attempts": 0,
        "steps": [],
        "errors": [],
        "warnings": [],
    }
    clarify = nodes["clarify_proposal"](state)
    state.update(clarify)
    parsed = nodes["parse_proposal"](state)
    assert clarify["status"] == "RECEIVED"
    assert parsed["status"] == "PARSED"
    assert parsed["quantities"]["value"] == 500.0


def test_full_node_chain_reaches_approval_request(services):
    nodes = build_nodes(services)
    state = {
        "thread_id": "t-chain",
        "proposal_id": 21,
        "steps": [],
        "errors": [],
        "warnings": [],
        "mocked_components": [],
    }
    state = _run_until(
        nodes,
        state,
        [
            "parse_proposal",
            "cluster_similar_proposals",
            "retrieve_budget_context",
            "request_cost_estimate",
            "calculate_quadratic_funding",
            "analyze_inspection",
            "verify_eligibility",
            "request_human_approval",
        ],
    )
    assert state["status"] == "AWAITING_HUMAN_APPROVAL"
    assert state["approval_status"] == "PENDING"
    assert state["approval_id"]
    assert state["cost_estimate_id"]
    assert state["funding_allocation_id"]


def test_cost_estimate_blocks_over_budget_proposal(services):
    nodes = build_nodes(services)
    state = {
        "thread_id": "t-budget",
        "proposal_id": 22,
        "steps": [],
        "errors": [],
        "warnings": [],
    }
    state = _run_until(
        nodes,
        state,
        ["parse_proposal", "cluster_similar_proposals", "retrieve_budget_context"],
    )
    updates = nodes["request_cost_estimate"](state)
    assert updates["status"] == "BLOCKED"
    assert updates["errors"][0]["code"] == "BUDGET_EXCEEDED"


def test_eligibility_node_rejects_unknown_secret(services):
    nodes = build_nodes(services)
    state = {
        "thread_id": "t-zk",
        "proposal_id": 21,
        "citizen_secret": "unknown-secret",
        "steps": [],
        "errors": [],
        "warnings": [],
    }
    updates = nodes["verify_eligibility"](state)
    assert updates["status"] == "INELIGIBLE"
    assert updates["eligibility_verified"] is False


def test_gate_accepts_preexisting_approval(services, repository):
    nodes = build_nodes(services)
    approval = repository.create_approval("t-gate", 21, "HIGH anomaly")
    repository.decide_approval(approval["id"], "APPROVED", "auditor-1")
    updates = nodes["human_approval_gate"](
        {
            "thread_id": "t-gate",
            "proposal_id": 21,
            "approval_required": True,
            "approval_id": approval["id"],
            "steps": [],
            "errors": [],
        }
    )
    assert updates["approval_status"] == "APPROVED"
    assert updates["status"] == "APPROVED"
