"""Real LangGraph ``StateGraph`` for Baladiya-Trust.

Workflow
--------
``parse_proposal``
  ├─ invalid ───────────────────────────────────────────────► ``record_result``
  ├─ missing information ──► ``clarify_proposal`` ──► back to parse or record
  └─ ok ──► ``cluster_similar_proposals`` ──► ``retrieve_budget_context``
        ──► ``request_cost_estimate`` ──► ``calculate_quadratic_funding``
        ──► ``analyze_inspection`` ──► ``verify_eligibility``
        ──► ``request_human_approval`` ──► ``human_approval_gate`` (interrupt)
        ──► ``prepare_settlement`` ──► ``record_result``

Persistence is provided by LangGraph's PostgreSQL checkpointer when available;
``memory`` is an explicit development fallback.  The backend actually used is
exposed on the runtime and in the health report, so the team can never mistake
MemorySaver for PostgreSQL.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from .contracts import ApprovalStatus, WorkflowStatus
from .dependencies import BaladiyaServices
from .nodes import build_nodes
from .state import AgentState, initial_state

logger = logging.getLogger("baladiya.graph")

NODES = (
    "parse_proposal",
    "clarify_proposal",
    "cluster_similar_proposals",
    "retrieve_budget_context",
    "request_cost_estimate",
    "calculate_quadratic_funding",
    "analyze_inspection",
    "verify_eligibility",
    "request_human_approval",
    "human_approval_gate",
    "prepare_settlement",
    "record_result",
)


def _after_parse(state: AgentState) -> str:
    if state.get("status") == WorkflowStatus.INVALID_PROPOSAL.value:
        return "invalid"
    if state.get("requires_clarification"):
        return "clarify"
    return "cluster"


def _after_clarify(state: AgentState) -> str:
    attempts = int(state.get("clarification_attempts", 0))
    limit = int(state.get("max_clarification_attempts", 2))
    has_response = bool((state.get("clarification_response") or "").strip())
    if has_response and attempts < limit:
        return "retry"
    return "stop"


def _after_budget(state: AgentState) -> str:
    return (
        "ok"
        if state.get("status") == WorkflowStatus.BUDGET_RETRIEVED.value
        else "stop"
    )


def _after_cost(state: AgentState) -> str:
    return (
        "ok"
        if state.get("status") == WorkflowStatus.COST_ESTIMATED.value
        else "stop"
    )


def _after_funding(state: AgentState) -> str:
    return (
        "ok"
        if state.get("status") == WorkflowStatus.FUNDING_ALLOCATED.value
        else "stop"
    )


def _after_inspection(state: AgentState) -> str:
    return (
        "ok"
        if state.get("status") == WorkflowStatus.INSPECTION_ANALYZED.value
        else "stop"
    )


def _after_eligibility(state: AgentState) -> str:
    return (
        "ok"
        if state.get("status") == WorkflowStatus.ELIGIBILITY_VERIFIED.value
        else "stop"
    )


def _after_approval_request(state: AgentState) -> str:
    return (
        "stop"
        if state.get("status") in {WorkflowStatus.FAILED.value, WorkflowStatus.BLOCKED.value}
        else "gate"
    )


def _after_approval(state: AgentState) -> str:
    approval_status = state.get("approval_status")
    if approval_status == ApprovalStatus.REJECTED.value:
        return "rejected"
    if approval_status == ApprovalStatus.PENDING.value:
        return "pending"
    if state.get("status") == WorkflowStatus.REJECTED.value:
        return "rejected"
    return "settle"


def build_graph(
    services: BaladiyaServices, checkpointer: Any | None = None
) -> Any:
    """Build and compile the StateGraph.

    The checkpointer is mandatory in production; ``None`` is accepted for very
    small unit tests that only inspect the graph structure.
    """

    nodes = build_nodes(services)
    graph = StateGraph(AgentState)
    for name in NODES:
        graph.add_node(name, nodes[name])

    graph.add_edge(START, "parse_proposal")
    graph.add_conditional_edges(
        "parse_proposal",
        _after_parse,
        {"invalid": "record_result", "clarify": "clarify_proposal", "cluster": "cluster_similar_proposals"},
    )
    graph.add_conditional_edges(
        "clarify_proposal",
        _after_clarify,
        {"retry": "parse_proposal", "stop": "record_result"},
    )
    graph.add_edge("cluster_similar_proposals", "retrieve_budget_context")
    graph.add_conditional_edges(
        "retrieve_budget_context",
        _after_budget,
        {"ok": "request_cost_estimate", "stop": "record_result"},
    )
    graph.add_conditional_edges(
        "request_cost_estimate",
        _after_cost,
        {"ok": "calculate_quadratic_funding", "stop": "record_result"},
    )
    graph.add_conditional_edges(
        "calculate_quadratic_funding",
        _after_funding,
        {"ok": "analyze_inspection", "stop": "record_result"},
    )
    graph.add_conditional_edges(
        "analyze_inspection",
        _after_inspection,
        {"ok": "verify_eligibility", "stop": "record_result"},
    )
    graph.add_conditional_edges(
        "verify_eligibility",
        _after_eligibility,
        {"ok": "request_human_approval", "stop": "record_result"},
    )
    graph.add_conditional_edges(
        "request_human_approval",
        _after_approval_request,
        {"gate": "human_approval_gate", "stop": "record_result"},
    )
    graph.add_conditional_edges(
        "human_approval_gate",
        _after_approval,
        {
            "settle": "prepare_settlement",
            "rejected": "record_result",
            "pending": "record_result",
        },
    )
    graph.add_edge("prepare_settlement", "record_result")
    graph.add_edge("record_result", END)

    return graph.compile(checkpointer=checkpointer)


class WorkflowRuntime:
    """Owns the checkpointer lifecycle and the compiled graph."""

    def __init__(
        self,
        services: BaladiyaServices,
        backend: str | None = None,
        database_url: str | None = None,
    ) -> None:
        self.services = services
        self.requested_backend = backend or services.settings.checkpoint_backend
        self.database_url = database_url or services.settings.database_url
        self.checkpointer: Any | None = None
        self.graph: Any | None = None
        self.backend = "unknown"
        self.warnings: list[str] = []
        self._context: Any | None = None

    def __enter__(self) -> "WorkflowRuntime":
        if self.requested_backend == "memory":
            self.checkpointer = MemorySaver()
            self.backend = "memory"
        else:
            try:
                from langgraph.checkpoint.postgres import PostgresSaver

                self._context = PostgresSaver.from_conn_string(self.database_url)
                self.checkpointer = self._context.__enter__()
                self.checkpointer.setup()
                self.backend = "postgres"
            except Exception as exc:
                if self.requested_backend == "postgres":
                    raise RuntimeError(
                        "PostgreSQL checkpointing was explicitly requested but "
                        f"could not be initialised: {type(exc).__name__}: {exc}"
                    ) from exc
                self.warnings.append(
                    "PostgreSQL checkpointing unavailable; using MemorySaver "
                    f"({type(exc).__name__}: {exc})."
                )
                logger.warning(self.warnings[-1])
                self.checkpointer = MemorySaver()
                self.backend = "memory"

        self.graph = build_graph(self.services, self.checkpointer)
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        if self._context is not None:
            self._context.__exit__(exc_type, exc, traceback)
        self._context = None

    def health(self) -> dict[str, Any]:
        settings = self.services.settings
        return {
            "status": "ok" if self.backend == "postgres" else "degraded",
            "checkpoint_backend": self.backend,
            "checkpoint_requested": self.requested_backend,
            "llm_mode": settings.llm_mode,
            "llm_is_mock": settings.should_use_mock_llm,
            "settlement_mode": getattr(self.services.settlement, "mode", "unknown"),
            "warnings": self.warnings,
        }


def create_runtime(
    services: BaladiyaServices | None = None,
    backend: str | None = None,
    database_url: str | None = None,
) -> WorkflowRuntime:
    return WorkflowRuntime(
        services or BaladiyaServices.create(),
        backend=backend,
        database_url=database_url,
    )


def thread_config(thread_id: str, recursion_limit: int = 50) -> dict[str, Any]:
    return {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": recursion_limit,
    }


def run_workflow(
    runtime: WorkflowRuntime,
    proposal_id: int,
    thread_id: str | None = None,
    proposal_text: str = "",
    municipality_id: str = "",
    proposal_source: str = "dashboard",
    clarification_response: str = "",
    citizen_secret: str = "",
    recursion_limit: int = 50,
) -> dict[str, Any]:
    if runtime.graph is None:
        raise RuntimeError("WorkflowRuntime must be entered before running the graph.")
    thread_id = thread_id or f"baladiya-{uuid.uuid4().hex[:10]}"
    state = initial_state(
        thread_id=thread_id,
        proposal_id=proposal_id,
        proposal_text=proposal_text,
        municipality_id=municipality_id,
        proposal_source=proposal_source,
        clarification_response=clarification_response,
        citizen_secret=citizen_secret,
        max_clarification_attempts=runtime.services.settings.max_clarification_attempts,
    )
    return runtime.graph.invoke(state, thread_config(thread_id, recursion_limit))


def resume_workflow(
    runtime: WorkflowRuntime,
    thread_id: str,
    decision: str,
    approver_ref: str = "dashboard-auditor",
    comment: str = "",
    recursion_limit: int = 50,
) -> dict[str, Any]:
    if runtime.graph is None:
        raise RuntimeError("WorkflowRuntime must be entered before resuming the graph.")
    payload = {
        "decision": decision.upper(),
        "approver_ref": approver_ref,
        "comment": comment,
    }
    return runtime.graph.invoke(
        Command(resume=payload), thread_config(thread_id, recursion_limit)
    )


def get_thread_state(runtime: WorkflowRuntime, thread_id: str) -> Any:
    if runtime.graph is None:
        raise RuntimeError("WorkflowRuntime must be entered before reading state.")
    return runtime.graph.get_state({"configurable": {"thread_id": thread_id}})
