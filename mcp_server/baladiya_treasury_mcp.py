"""``BaladiyaTreasuryMCP`` - FastMCP server for Track 4 Baladiya-Trust.

Run it with::

    python -m mcp_server.baladiya_treasury_mcp

Interactive inspector (Node/npm)::

    npx @modelcontextprotocol/inspector python -m mcp_server.baladiya_treasury_mcp

Resources
---------
* ``baladiya://municipality/{code}/budget``
* ``baladiya://funding-rounds/{round_id}``
* ``baladiya://projects/{proposal_id}/status``
* ``baladiya://policy/public-works``

Tools
-----
Search similar proposals, budget context, deterministic cost estimate,
Quadratic Funding, inspection anomaly, eligibility, human approval request and
*preparation* of a settlement request.  There is deliberately no tool that
executes a settlement or bypasses the human approval gate.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Annotated, Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pydantic import Field  # noqa: E402

try:  # mcp < 2
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("BaladiyaTreasuryMCP")
    MCP_IMPLEMENTATION = "FastMCP"
except ModuleNotFoundError:  # mcp >= 2 renamed FastMCP to MCPServer
    from mcp.server.mcpserver import MCPServer

    mcp = MCPServer("BaladiyaTreasuryMCP")
    MCP_IMPLEMENTATION = "MCPServer"

from agent.baladiya.config import Settings  # noqa: E402
from agent.baladiya.data_source import (  # noqa: E402
    ApprovalError,
    InMemoryRepository,
    MunicipalityNotFound,
    ProposalNotFound,
    get_repository,
)
from agent.baladiya.services import (  # noqa: E402
    analyze_inspection,
    calculate_funding,
    estimate_cost,
    load_budget_context,
    load_proposal,
    prepare_settlement_request,
    request_approval,
    search_similar,
    verify_eligibility,
)
from agent.baladiya.skills import (  # noqa: E402
    DarjaProposalClustererSkill,
    QuadraticFundingMathSkill,
    ZKSoulboundResidencyVoterSkill,
)

REPO: InMemoryRepository = get_repository()
CLUSTERER = DarjaProposalClustererSkill()
QF_SKILL = QuadraticFundingMathSkill()
ZK_SKILL = ZKSoulboundResidencyVoterSkill()


def _settings() -> Settings:
    return Settings.from_env()


def _json(payload: Any) -> str:
    if hasattr(payload, "model_dump"):
        payload = payload.model_dump(mode="json")
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


# --------------------------------------------------------------------- resources
@mcp.resource(
    "baladiya://municipality/{code}/budget",
    name="municipal-budget-context",
    description="Annual, committed and available municipal budget with category envelopes.",
)
def municipal_budget_resource(code: str) -> str:
    """Budget context for a municipality (fixture data in this repository)."""

    budget = REPO.get_budget(code)
    if not budget:
        raise MunicipalityNotFound(f"Municipality {code} was not found.")
    return _json(
        {
            "municipality_id": budget["id"],
            "name": budget["name"],
            "governorate": budget["governorate"],
            "fiscal_year": budget["fiscal_year"],
            "annual_budget_tnd": budget["annual_budget_tnd"],
            "committed_tnd": budget["committed_tnd"],
            "available_tnd": budget["available_tnd"],
            "categories": budget["categories"],
            "provenance": "fixture",
        }
    )


@mcp.resource(
    "baladiya://funding-rounds/{round_id}",
    name="funding-round",
    description="Quadratic Funding round, envelope and contributor cap.",
)
def funding_round_resource(round_id: str) -> str:
    try:
        key = int(round_id)
    except ValueError as exc:
        raise ValueError("round_id must be an integer.") from exc
    for municipality_code in ("KAS", "TUN"):
        round_info = REPO.get_funding_round(municipality_code)
        if round_info and int(round_info["id"]) == key:
            return _json({**round_info, "provenance": "fixture"})
    raise ValueError(f"Funding round {round_id} was not found.")


@mcp.resource(
    "baladiya://projects/{proposal_id}/status",
    name="project-status",
    description="Public status of a proposal/project, without personal data.",
)
def project_status_resource(proposal_id: str) -> str:
    try:
        key = int(proposal_id)
    except ValueError as exc:
        raise ValueError("proposal_id must be an integer.") from exc
    status = REPO.get_project_status(key)
    if not status:
        raise ProposalNotFound(f"Proposal {proposal_id} was not found.")
    return _json(status)


@mcp.resource(
    "baladiya://policy/public-works",
    name="public-works-policy",
    description="Track 4 public-works, approval and privacy policy context.",
)
def public_works_policy_resource() -> str:
    return _json(REPO.get_policy())


# ------------------------------------------------------------------------- tools
@mcp.tool(
    name="search_similar_proposals",
    description="Rank semantically similar proposals. Never auto-merges proposals.",
)
def search_similar_proposals(
    proposal_text: Annotated[str, Field(min_length=3, max_length=4000)],
    municipality_code: Annotated[str, Field(min_length=2, max_length=8)] = "KAS",
    threshold: Annotated[float, Field(ge=0, le=1)] = 0.55,
    top_k: Annotated[int, Field(ge=1, le=20)] = 5,
) -> dict[str, Any]:
    return search_similar(
        REPO,
        text=proposal_text,
        municipality_code=municipality_code,
        threshold=threshold,
        top_k=top_k,
        skill=CLUSTERER,
    )


@mcp.tool(
    name="get_budget_context",
    description="Returns the deterministic municipal budget context for a category.",
)
def get_budget_context(
    municipality_code: Annotated[str, Field(min_length=2, max_length=8)],
    category: Annotated[str, Field(min_length=2, max_length=32)] = "voirie",
) -> dict[str, Any]:
    budget = REPO.get_budget(municipality_code)
    if not budget:
        raise MunicipalityNotFound(f"Municipality {municipality_code} was not found.")
    envelope = REPO.get_category_envelope(municipality_code, category)
    annual = float(budget["annual_budget_tnd"])
    committed = float(budget["committed_tnd"])
    category_envelope = float(envelope.get("envelope_tnd", 0.0))
    category_committed = float(envelope.get("committed_tnd", 0.0))
    return {
        "municipality_id": budget["id"],
        "municipality_name": budget["name"],
        "governorate": budget["governorate"],
        "fiscal_year": budget["fiscal_year"],
        "annual_budget_tnd": round(annual, 2),
        "committed_tnd": round(committed, 2),
        "available_tnd": round(max(0.0, annual - committed), 2),
        "category": category,
        "category_envelope_tnd": round(category_envelope, 2),
        "category_committed_tnd": round(category_committed, 2),
        "category_available_tnd": round(
            max(0.0, category_envelope - category_committed), 2
        ),
        "currency": "TND",
        "provenance": "fixture",
    }


@mcp.tool(
    name="request_cost_estimate",
    description="Deterministic cost estimate from the documented public-works rate table.",
)
def request_cost_estimate(
    proposal_id: Annotated[int, Field(gt=0)],
    category: Annotated[str | None, Field(default=None, max_length=32)] = None,
    quantity: Annotated[float | None, Field(default=None, ge=0)] = None,
    unit: Annotated[str | None, Field(default=None, max_length=16)] = None,
) -> dict[str, Any]:
    proposal = load_proposal(REPO, proposal_id)
    estimate = estimate_cost(
        REPO,
        proposal,
        category=category,
        quantity=quantity,
        unit=unit,
    )
    return estimate.model_dump(mode="json")


@mcp.tool(
    name="calculate_quadratic_funding",
    description="Deterministic QF matching in integer millimes, capped by the envelope.",
)
def calculate_quadratic_funding(
    contributions_tnd: Annotated[list[float], Field(min_length=0, max_length=10000)],
    envelope_tnd: Annotated[float, Field(ge=0)],
    contributor_cap_tnd: Annotated[float | None, Field(default=None, gt=0)] = None,
) -> dict[str, Any]:
    return QF_SKILL.execute(
        contributions_tnd=contributions_tnd,
        envelope_tnd=envelope_tnd,
        contributor_cap_tnd=contributor_cap_tnd,
    )


@mcp.tool(
    name="get_inspection_anomaly",
    description="Retrieves Student 2's inspection/anomaly result for a proposal.",
)
def get_inspection_anomaly(
    proposal_id: Annotated[int, Field(gt=0)],
) -> dict[str, Any]:
    proposal = load_proposal(REPO, proposal_id)
    return analyze_inspection(REPO, proposal).model_dump(mode="json")


@mcp.tool(
    name="check_eligibility",
    description="Checks residency with a salted Merkle commitment and a nullifier. Not a ZK proof.",
)
def check_eligibility(
    proposal_id: Annotated[int, Field(gt=0)],
    citizen_secret: Annotated[str, Field(min_length=8, max_length=256)],
    election_id: Annotated[str, Field(min_length=3, max_length=64)] = "BALADIYA-2026",
) -> dict[str, Any]:
    proposal = load_proposal(REPO, proposal_id)
    result = verify_eligibility(
        REPO,
        proposal,
        citizen_secret=citizen_secret,
        skill=ZK_SKILL,
        election_id=election_id,
    )
    return result.model_dump(mode="json")


@mcp.tool(
    name="request_human_approval",
    description="Creates a PENDING human approval request; it cannot approve itself.",
)
def request_human_approval(
    thread_id: Annotated[str, Field(min_length=3, max_length=128)],
    proposal_id: Annotated[int, Field(gt=0)],
    reason: Annotated[str, Field(min_length=5, max_length=1000)],
) -> dict[str, Any]:
    proposal = load_proposal(REPO, proposal_id)
    approval = request_approval(REPO, thread_id, proposal, reason)
    return {
        "approval_id": approval["id"],
        "thread_id": approval["thread_id"],
        "proposal_id": approval["proposal_id"],
        "status": approval["status"],
        "requested_at": approval["requested_at"],
        "note": "A human auditor must decide through the dashboard/backend.",
    }


@mcp.tool(
    name="prepare_settlement_request",
    description=(
        "Prepares a settlement request ONLY when an APPROVED human decision exists. "
        "It never executes the on-chain transfer."
    ),
)
def prepare_settlement_request_tool(
    thread_id: Annotated[str, Field(min_length=3, max_length=128)],
    proposal_id: Annotated[int, Field(gt=0)],
    approval_id: Annotated[int, Field(gt=0)],
    amount_tnd: Annotated[float, Field(gt=0)],
    cost_estimate_id: Annotated[int | None, Field(default=None, gt=0)] = None,
    funding_allocation_id: Annotated[int | None, Field(default=None, gt=0)] = None,
) -> dict[str, Any]:
    approval = REPO.get_approval(approval_id)
    if not approval:
        raise ApprovalError(f"Approval {approval_id} was not found.")
    if approval["status"] != "APPROVED":
        return {
            "status": "BLOCKED",
            "reason": (
                "Settlement preparation requires an APPROVED human decision "
                f"(current status: {approval['status']})."
            ),
            "approval_id": approval_id,
        }
    proposal = load_proposal(REPO, proposal_id)
    request = prepare_settlement_request(
        REPO,
        thread_id=thread_id,
        proposal=proposal,
        amount_tnd=amount_tnd,
        approval=approval,
        approval_required=True,
        cost_estimate_id=cost_estimate_id,
        funding_allocation_id=funding_allocation_id,
    )
    return {
        **request.model_dump(mode="json"),
        "note": "Prepared only. Submission is performed by the LangGraph settlement node.",
    }


# ----------------------------------------------------------------------- prompts
@mcp.prompt(
    name="understand_proposal",
    description="Interpret a Derja/French municipal proposal without inventing figures.",
)
def understand_proposal_prompt(
    citizen_text: str,
    language_hint: str = "",
) -> str:
    return (
        "You are the Baladiya-Trust proposal understanding component.\n"
        f"Language hint: {language_hint or 'unknown'}.\n"
        "Normalise the text, identify the public-works category, list missing "
        "information and write a neutral French summary. Do NOT output any cost, "
        "budget, QF amount, anomaly score, eligibility decision, approval or "
        "transaction hash.\n\n"
        f"Citizen text:\n{citizen_text}"
    )


@mcp.prompt(
    name="explain_similar_candidates",
    description="Explain similarity candidates and why validation is required.",
)
def explain_similar_candidates_prompt(candidates_json: str) -> str:
    return (
        "Explain the following similar-proposal candidates to a municipal agent. "
        "State that candidates are suggestions and that no proposal is merged "
        "without the required validation. Do not invent scores.\n\n"
        f"Candidates JSON:\n{candidates_json}"
    )


@mcp.prompt(
    name="explain_cost_estimate",
    description="Explain a deterministic cost estimate line by line.",
)
def explain_cost_estimate_prompt(estimate_json: str) -> str:
    return (
        "Explain this deterministic cost estimate in clear French/Derja-friendly "
        "language. Reuse only the numbers present in the JSON. Do not recalculate "
        "or invent prices.\n\n"
        f"Estimate JSON:\n{estimate_json}"
    )


@mcp.prompt(
    name="explain_funding_allocation",
    description="Explain a Quadratic Funding allocation and its envelope cap.",
)
def explain_funding_allocation_prompt(allocation_json: str) -> str:
    return (
        "Explain this Quadratic Funding result. Mention the formula, the integer "
        "millime rounding and whether the envelope capped the allocation. Never "
        "change the amounts.\n\n"
        f"Allocation JSON:\n{allocation_json}"
    )


@mcp.prompt(
    name="summarize_inspection_anomaly",
    description="Summarize an inspection anomaly for an auditor.",
)
def summarize_inspection_anomaly_prompt(anomaly_json: str) -> str:
    return (
        "Summarize this inspection/anomaly result for a municipal auditor. "
        "Use only the provided severity, reasons and scores. Explain why human "
        "approval may be required; do not invent evidence.\n\n"
        f"Anomaly JSON:\n{anomaly_json}"
    )


@mcp.prompt(
    name="prepare_approval_summary",
    description="Prepare a concise approval summary for a human decision.",
)
def prepare_approval_summary_prompt(approval_json: str) -> str:
    return (
        "Prepare a one-page approval summary for a municipal auditor. Include the "
        "proposal, deterministic cost, QF allocation, inspection severity and the "
        "policy reason requiring approval. Do not make the decision yourself.\n\n"
        f"Approval context JSON:\n{approval_json}"
    )


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
