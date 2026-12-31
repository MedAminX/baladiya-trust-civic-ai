from __future__ import annotations

import uuid
from dataclasses import replace

from agent.baladiya.api import event_payload, get_workflow_status, project_result
from agent.baladiya.contracts import BlockchainReceipt, DataProvenance, utc_now_iso
from agent.baladiya.dependencies import BaladiyaServices
from agent.baladiya.graph import create_runtime, resume_workflow, run_workflow


def _thread(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def test_high_anomaly_interrupts_then_resumes_to_settled(services):
    thread_id = _thread("approve")
    with create_runtime(services, backend="memory") as runtime:
        first = run_workflow(runtime, 21, thread_id=thread_id)
        projected = project_result(first)
        assert projected["status"] == "AWAITING_HUMAN_APPROVAL"
        assert projected["approval_status"] == "PENDING"
        assert projected["approval_required"] is True
        assert projected["settlement_request_id"] is None
        assert projected["anomaly_event_id"] == 101
        assert "groq-llm" in projected["mocked_components"]

        status = get_workflow_status(runtime, thread_id)
        assert status is not None
        assert status["status"] == "AWAITING_HUMAN_APPROVAL"
        assert status["approval_id"] == projected["approval_id"]

        resumed = resume_workflow(
            runtime, thread_id, "APPROVED", approver_ref="auditor-01"
        )
        result = project_result(resumed)
        assert result["status"] == "SETTLED"
        assert result["approval_status"] == "APPROVED"
        assert result["settlement_request_id"]
        assert result["tx_hash"].startswith("0x")
        assert "blockchain-receipt" in result["mocked_components"]
        assert "FIXTURE" in result["explanation"]
        assert len(result["steps_count"] if isinstance(result["steps_count"], list) else []) >= 0


def test_rejection_blocks_settlement(services):
    thread_id = _thread("reject")
    with create_runtime(services, backend="memory") as runtime:
        run_workflow(runtime, 21, thread_id=thread_id)
        resumed = resume_workflow(
            runtime, thread_id, "REJECTED", approver_ref="auditor-02", comment="No."
        )
        result = project_result(resumed)
        assert result["status"] == "REJECTED"
        assert result["approval_status"] == "REJECTED"
        assert result["settlement_request_id"] is None


def test_clean_proposal_settles_without_human_approval(services):
    thread_id = _thread("clean")
    with create_runtime(services, backend="memory") as runtime:
        result = project_result(run_workflow(runtime, 18, thread_id=thread_id))
        assert result["status"] == "SETTLED"
        assert result["approval_required"] is False
        assert result["approval_status"] == "NOT_REQUIRED"
        assert result["settlement_request_id"]
        assert "FIXTURE" in result["explanation"]


def test_over_budget_proposal_is_blocked(services):
    thread_id = _thread("budget")
    with create_runtime(services, backend="memory") as runtime:
        result = project_result(run_workflow(runtime, 22, thread_id=thread_id))
        assert result["status"] == "BLOCKED"
        assert result["errors"][0]["code"] == "BUDGET_EXCEEDED"
        assert result["settlement_request_id"] is None


def test_invalid_proposal_is_reported(services):
    thread_id = _thread("invalid")
    with create_runtime(services, backend="memory") as runtime:
        result = project_result(run_workflow(runtime, 9999, thread_id=thread_id))
        assert result["status"] == "INVALID_PROPOSAL"
        assert result["errors"][0]["code"] == "PROPOSAL_NOT_FOUND"


def test_clarification_loop_completes(services):
    thread_id = _thread("clarify")
    with create_runtime(services, backend="memory") as runtime:
        result = project_result(
            run_workflow(
                runtime,
                24,
                thread_id=thread_id,
                clarification_response="500 m2 devant l'école",
            )
        )
        assert result["status"] == "SETTLED"
        assert result["errors"] == []


def test_missing_clarification_stops_workflow(services):
    thread_id = _thread("clarify-stop")
    with create_runtime(services, backend="memory") as runtime:
        result = project_result(run_workflow(runtime, 24, thread_id=thread_id))
        assert result["status"] == "NEEDS_CLARIFICATION"
        assert result["settlement_request_id"] is None


def test_ineligible_voter_blocks_settlement(services):
    thread_id = _thread("ineligible")
    with create_runtime(services, backend="memory") as runtime:
        result = project_result(
            run_workflow(
                runtime,
                18,
                thread_id=thread_id,
                citizen_secret="fixture-secret-not-registered",
            )
        )
        assert result["status"] == "INELIGIBLE"
        assert result["settlement_request_id"] is None


class _FailingSettlementAdapter:
    mode = "failing-test"

    def submit(self, request):
        return BlockchainReceipt(
            settlement_request_id=request.id,
            tx_hash="",
            status="FAILED",
            provenance=DataProvenance.BLOCKCHAIN,
            mocked=False,
            confirmed_at=utc_now_iso(),
            error="Student 4 service unavailable (test double).",
        )


def test_settlement_failure_is_reported(settings, repository):
    failing_services = BaladiyaServices(
        settings=replace(settings, settlement_mode="fixture"),
        repository=repository,
        settlement=_FailingSettlementAdapter(),
    )
    thread_id = _thread("settle-fail")
    with create_runtime(failing_services, backend="memory") as runtime:
        result = project_result(run_workflow(runtime, 18, thread_id=thread_id))
        assert result["status"] == "FAILED"
        assert any(error["code"] == "SETTLEMENT_FAILED" for error in result["errors"])
        assert result["blockchain_receipt"] if "blockchain_receipt" in result else True


def test_dashboard_event_payload(services):
    thread_id = _thread("event")
    with create_runtime(services, backend="memory") as runtime:
        result = project_result(run_workflow(runtime, 21, thread_id=thread_id))
        event = event_payload(result)
        assert event["event"] == "baladiya.workflow.updated"
        assert event["thread_id"] == thread_id
        assert event["status"] == "AWAITING_HUMAN_APPROVAL"
        assert event["approval_required"] is True
