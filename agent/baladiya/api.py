"""Dashboard/backend integration helpers.

Student 5 can poll or stream the workflow status without reading LangGraph
internals.  The projection always uses the stable :class:`AgentResult` contract.
"""

from __future__ import annotations

from typing import Any

from .contracts import (
    AgentError,
    AgentResult,
    ApprovalStatus,
    WorkflowStatus,
    utc_now_iso,
)
from .graph import WorkflowRuntime, get_thread_state


def project_result(state: dict[str, Any]) -> dict[str, Any]:
    """Return an AgentResult even when the graph is interrupted."""

    if state.get("final_result"):
        return dict(state["final_result"])

    status = str(state.get("status") or WorkflowStatus.RECEIVED.value)
    approval_status = str(state.get("approval_status") or ApprovalStatus.NOT_REQUIRED.value)
    if approval_status == ApprovalStatus.PENDING.value:
        status = WorkflowStatus.AWAITING_HUMAN_APPROVAL.value
    if status not in {item.value for item in WorkflowStatus}:
        status = WorkflowStatus.FAILED.value
    if approval_status not in {item.value for item in ApprovalStatus}:
        approval_status = ApprovalStatus.NOT_REQUIRED.value
    receipt = state.get("blockchain_receipt") or {}
    result = AgentResult(
        thread_id=state.get("thread_id", ""),
        proposal_id=int(state.get("proposal_id", 0)),
        status=WorkflowStatus(status),
        current_step=str(state.get("current_step", "start")),
        cost_estimate_id=state.get("cost_estimate_id"),
        funding_allocation_id=state.get("funding_allocation_id"),
        anomaly_event_id=state.get("anomaly_event_id"),
        approval_required=bool(state.get("approval_required")),
        approval_id=state.get("approval_id"),
        approval_status=ApprovalStatus(approval_status),
        settlement_request_id=state.get("settlement_request_id"),
        tx_hash=receipt.get("tx_hash") or None,
        explanation=str(state.get("explanation", "")),
        errors=[AgentError.model_validate(item) for item in state.get("errors", [])],
        warnings=list(dict.fromkeys(state.get("warnings", []))),
        steps_count=len(state.get("steps", [])),
        mocked_components=list(dict.fromkeys(state.get("mocked_components", []))),
        generated_at=utc_now_iso(),
    )
    return result.model_dump(mode="json")


def get_workflow_status(runtime: WorkflowRuntime, thread_id: str) -> dict[str, Any] | None:
    snapshot = get_thread_state(runtime, thread_id)
    if snapshot is None or not getattr(snapshot, "values", None):
        return None
    values = dict(snapshot.values)
    projected = project_result(values)
    next_nodes = list(getattr(snapshot, "next", ()) or ())
    if next_nodes and projected["status"] not in {
        WorkflowStatus.SETTLED.value,
        WorkflowStatus.REJECTED.value,
        WorkflowStatus.BLOCKED.value,
        WorkflowStatus.FAILED.value,
    }:
        projected["status"] = WorkflowStatus.AWAITING_HUMAN_APPROVAL.value
    return projected


def event_payload(result: dict[str, Any]) -> dict[str, Any]:
    """Event shape for Student 5's SSE/WebSocket stream."""

    return {
        "event": "baladiya.workflow.updated",
        "thread_id": result.get("thread_id"),
        "proposal_id": result.get("proposal_id"),
        "status": result.get("status"),
        "current_step": result.get("current_step"),
        "approval_required": result.get("approval_required"),
        "approval_status": result.get("approval_status"),
        "explanation": result.get("explanation"),
        "error_count": len(result.get("errors", [])),
        "emitted_at": utc_now_iso(),
    }


def health_report(runtime: WorkflowRuntime) -> dict[str, Any]:
    return runtime.health()
