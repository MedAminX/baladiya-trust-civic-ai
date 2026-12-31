from __future__ import annotations

import asyncio
import json

import pytest

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp_server import baladiya_treasury_mcp as server  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


def _structured(result):
    if isinstance(result, tuple):
        content, structured = result
        if structured is not None:
            return structured
        text = content[0].text
        return json.loads(text)
    text = result[0].text if isinstance(result, list) else str(result)
    return json.loads(text)


def test_server_name_is_exact():
    assert server.mcp.name == "BaladiyaTreasuryMCP"


def test_tools_resources_and_prompts_are_registered():
    tools = _run(server.mcp.list_tools())
    tool_names = {tool.name for tool in tools}
    assert {
        "search_similar_proposals",
        "get_budget_context",
        "request_cost_estimate",
        "calculate_quadratic_funding",
        "get_inspection_anomaly",
        "check_eligibility",
        "request_human_approval",
        "prepare_settlement_request",
    } <= tool_names

    prompts = _run(server.mcp.list_prompts())
    prompt_names = {prompt.name for prompt in prompts}
    assert {
        "understand_proposal",
        "explain_similar_candidates",
        "explain_cost_estimate",
        "explain_funding_allocation",
        "summarize_inspection_anomaly",
        "prepare_approval_summary",
    } <= prompt_names

    resources = _run(server.mcp.list_resources())
    assert any("policy/public-works" in str(item.uri) for item in resources)

    templates = _run(server.mcp.list_resource_templates())
    template_uris = {str(item.uriTemplate) for item in templates}
    assert {
        "baladiya://municipality/{code}/budget",
        "baladiya://funding-rounds/{round_id}",
        "baladiya://projects/{proposal_id}/status",
    } <= template_uris


def test_qf_tool_is_deterministic():
    first = _structured(
        _run(
            server.mcp.call_tool(
                "calculate_quadratic_funding",
                {"contributions_tnd": [1, 1, 1], "envelope_tnd": 100},
            )
        )
    )
    second = _structured(
        _run(
            server.mcp.call_tool(
                "calculate_quadratic_funding",
                {"contributions_tnd": [1, 1, 1], "envelope_tnd": 100},
            )
        )
    )
    assert first["matching_millimes"] == second["matching_millimes"] == 5649
    assert first["exact_matching_tnd"] == 6.0


def test_budget_resource_and_cost_tool():
    contents = _run(server.mcp.read_resource("baladiya://municipality/KAS/budget"))
    payload = json.loads(contents[0].content)
    assert payload["municipality_id"] == "KAS"
    assert payload["categories"]["voirie"]["envelope_tnd"] == 300_000

    estimate = _structured(
        _run(server.mcp.call_tool("request_cost_estimate", {"proposal_id": 21}))
    )
    assert estimate["total_tnd"] == 221_760.0
    assert "price_source" in estimate


def test_search_tool_never_auto_merges():
    result = _structured(
        _run(
            server.mcp.call_tool(
                "search_similar_proposals",
                {
                    "proposal_text": "Réparation de la route devant l'école primaire",
                    "municipality_code": "KAS",
                    "threshold": 0.3,
                },
            )
        )
    )
    assert result["auto_merge"] is False
    assert result["requires_validation"] is True


def test_settlement_tool_requires_approved_human_decision():
    thread_id = "mcp-thread-" + str(id(object()))
    approval = _structured(
        _run(
            server.mcp.call_tool(
                "request_human_approval",
                {
                    "thread_id": thread_id,
                    "proposal_id": 21,
                    "reason": "HIGH inspection anomaly requires review.",
                },
            )
        )
    )
    assert approval["status"] == "PENDING"

    blocked = _structured(
        _run(
            server.mcp.call_tool(
                "prepare_settlement_request",
                {
                    "thread_id": thread_id,
                    "proposal_id": 21,
                    "approval_id": approval["approval_id"],
                    "amount_tnd": 1220.025,
                },
            )
        )
    )
    assert blocked["status"] == "BLOCKED"

    server.REPO.decide_approval(
        approval["approval_id"], "APPROVED", "auditor-mcp", "Reviewed."
    )
    prepared = _structured(
        _run(
            server.mcp.call_tool(
                "prepare_settlement_request",
                {
                    "thread_id": thread_id,
                    "proposal_id": 21,
                    "approval_id": approval["approval_id"],
                    "amount_tnd": 1220.025,
                },
            )
        )
    )
    assert prepared["status"] == "PREPARED"
    assert prepared["approval_id"] == approval["approval_id"]


def test_eligibility_tool_hides_secret():
    result = _structured(
        _run(
            server.mcp.call_tool(
                "check_eligibility",
                {
                    "proposal_id": 21,
                    "citizen_secret": "fixture-citizen-secret-kas-001",
                },
            )
        )
    )
    assert result["eligible"] is True
    assert result["is_zero_knowledge"] is False
    assert "fixture-citizen-secret-kas-001" not in json.dumps(result)


def test_prompt_endpoint():
    prompt = _run(
        server.mcp.get_prompt(
            "understand_proposal",
            {"citizen_text": "Réparation de la route.", "language_hint": "fr"},
        )
    )
    assert "Baladiya-Trust" in prompt.messages[0].content.text
