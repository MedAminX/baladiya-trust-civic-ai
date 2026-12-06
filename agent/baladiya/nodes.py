"""LangGraph nodes for the Baladiya-Trust workflow.

Each node is a small, independently testable function built by
``build_nodes(services)``.  Nodes never compute financial values themselves:
they call the Skills/Services and only shape the typed state.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable

from langgraph.types import interrupt

from .contracts import (
    AgentError,
    AgentResult,
    ApprovalStatus,
    DataProvenance,
    ParsedProposal,
    Severity,
    WorkflowStatus,
    utc_now_iso,
)
from .dependencies import BaladiyaServices
from .data_source import ApprovalError, MunicipalityNotFound, ProposalNotFound
from .services import (
    analyze_inspection as analyze_inspection_service,
    calculate_funding,
    estimate_cost,
    load_budget_context,
    load_proposal,
    prepare_settlement_request,
    record_receipt,
    request_approval,
    search_similar,
    verify_eligibility,
)
from .settlement import submit_settlement

logger = logging.getLogger("baladiya.agent")

Node = Callable[[dict[str, Any]], dict[str, Any]]


def _step(node: str, status: str, **details: Any) -> dict[str, Any]:
    logger.info("node=%s status=%s details=%s", node, status, details)
    return {
        "current_step": node,
        "updated_at": utc_now_iso(),
        "steps": [
            {
                "node": node,
                "status": status,
                "at": utc_now_iso(),
                "details": details,
            }
        ],
    }


def _error(
    node: str,
    code: str,
    message: str,
    *,
    status: str = "FAILED",
    recoverable: bool = False,
) -> dict[str, Any]:
    logger.warning("node=%s error=%s message=%s", node, code, message)
    return {
        "status": status,
        "explanation": message,
        "errors": [
            AgentError(
                code=code, message=message, node=node, recoverable=recoverable
            ).model_dump(mode="json")
        ],
        **_step(node, "error", code=code, message=message),
    }


def _warning(state: dict[str, Any], message: str) -> list[str]:
    return [message]


def build_nodes(services: BaladiyaServices) -> dict[str, Node]:
    repo = services.repository
    settings = services.settings

    # ------------------------------------------------------------------ parse
    def parse_proposal(state: dict[str, Any]) -> dict[str, Any]:
        node = "parse_proposal"
        try:
            proposal = load_proposal(repo, int(state["proposal_id"]))
        except ProposalNotFound as exc:
            return _error(node, "PROPOSAL_NOT_FOUND", str(exc), status="INVALID_PROPOSAL")

        text = (state.get("proposal_text") or proposal.get("text") or "").strip()
        if len(text) < 10 or not any(char.isalpha() for char in text):
            return _error(
                node,
                "INVALID_PROPOSAL",
                "The proposal text is empty or too short to be actionable.",
                status="INVALID_PROPOSAL",
            )

        analysis = services.clusterer.execute(
            text,
            municipality_code=proposal["municipality_id"],
            known_proposals=[],
            threshold=settings.similarity_threshold,
            proposal_id=int(proposal["id"]),
        )
        llm_result = services.llm.interpret(text) if services.llm else {}
        warnings: list[str] = list(state.get("warnings", []))
        mocked: list[str] = []
        if llm_result.get("is_mock"):
            mocked.append("groq-llm")
            reason = llm_result.get("fallback_reason") or "mock mode"
            warnings.append(f"LLM provider=mock: {reason}")

        declared_category = proposal.get("category") or "autre"
        category = (
            declared_category
            if declared_category != "autre"
            else analysis["category"]
        )
        if category == "autre" and llm_result.get("category"):
            category = str(llm_result["category"])
        language = analysis["language"]
        if language == "unknown" and llm_result.get("language"):
            language = str(llm_result["language"])

        quantity = float(proposal.get("quantity") or 0.0)
        if quantity <= 0 and re.search(r"\d", text):
            quantity = float(analysis.get("quantity") or 0.0)
        unit = proposal.get("unit") or analysis.get("unit") or "m2"
        missing: list[str] = []
        if quantity <= 0:
            missing.append("quantity")
        missing.extend(
            field
            for field in (llm_result.get("missing_fields") or [])
            if field not in missing
        )
        requires_clarification = bool(missing)
        question = (
            "Merci de préciser la quantité de travaux (m², lampadaires, sites) "
            "et l'emplacement exact de la proposition."
            if requires_clarification
            else ""
        )
        parsed = ParsedProposal(
            proposal_id=int(proposal["id"]),
            language=language,  # type: ignore[arg-type]
            category=category,
            municipality_id=proposal["municipality_id"],
            governorate=proposal["governorate"],
            zone=proposal.get("zone") or str(llm_result.get("location_hint", "")),
            quantity=quantity,
            unit=unit,
            normalized_text=analysis["normalized_text"],
            summary_fr=str(llm_result.get("summary_fr", "")),
            actionable=not requires_clarification,
            missing_fields=missing,
            llm_provider=str(llm_result.get("provider", "deterministic")),
            llm_model=str(llm_result.get("model", "rules")),
            llm_is_mock=bool(llm_result.get("is_mock", True)),
            confidence=float(llm_result.get("confidence", analysis.get("confidence", 0.0))),
        )
        return {
            "proposal_text": text,
            "municipality_id": proposal["municipality_id"],
            "language": language,
            "category": category,
            "zone": parsed.zone,
            "quantities": {"value": quantity, "unit": unit},
            "parsed_proposal": parsed.model_dump(mode="json"),
            "llm_provider": parsed.llm_provider,
            "llm_model": parsed.llm_model,
            "llm_is_mock": parsed.llm_is_mock,
            "requires_clarification": requires_clarification,
            "clarification_question": question,
            "status": (
                WorkflowStatus.NEEDS_CLARIFICATION.value
                if requires_clarification
                else WorkflowStatus.PARSED.value
            ),
            "warnings": warnings,
            "mocked_components": mocked,
            **_step(
                node,
                "ok",
                category=category,
                language=language,
                quantity=quantity,
                unit=unit,
                llm_provider=parsed.llm_provider,
                llm_is_mock=parsed.llm_is_mock,
                requires_clarification=requires_clarification,
            ),
        }

    # ----------------------------------------------------------- clarification
    def clarify_proposal(state: dict[str, Any]) -> dict[str, Any]:
        node = "clarify_proposal"
        attempts = int(state.get("clarification_attempts", 0)) + 1
        response = (state.get("clarification_response") or "").strip()
        if response:
            merged = f"{state.get('proposal_text', '')}\nClarification citoyen: {response}"
            return {
                "clarification_attempts": attempts,
                "proposal_text": merged,
                "requires_clarification": False,
                "status": WorkflowStatus.RECEIVED.value,
                **_step(node, "clarification_received", attempt=attempts),
            }
        question = state.get("clarification_question") or (
            "Merci de préciser la quantité et l'emplacement des travaux."
        )
        return {
            "clarification_attempts": attempts,
            "status": WorkflowStatus.NEEDS_CLARIFICATION.value,
            "explanation": question,
            **_step(node, "awaiting_clarification", attempt=attempts),
        }

    # --------------------------------------------------------------- clustering
    def cluster_similar_proposals(state: dict[str, Any]) -> dict[str, Any]:
        node = "cluster_similar_proposals"
        try:
            proposal = load_proposal(repo, int(state["proposal_id"]))
            analysis = search_similar(
                repo,
                text=state.get("proposal_text") or proposal["text"],
                municipality_code=proposal["municipality_id"],
                threshold=settings.similarity_threshold,
                top_k=5,
                proposal_id=int(proposal["id"]),
                skill=services.clusterer,
            )
        except Exception as exc:
            return {
                "similar_candidates": [],
                "candidate_duplicate": False,
                "warnings": _warning(state, f"Similarity search skipped: {exc}"),
                **_step(node, "degraded", error=str(exc)),
            }

        candidates = analysis["candidates"]
        duplicate = any(
            float(candidate["similarity"]) >= settings.duplicate_threshold
            for candidate in candidates
        )
        updates: dict[str, Any] = {
            "similar_candidates": candidates,
            "candidate_duplicate": duplicate,
            "status": WorkflowStatus.CLUSTERED.value,
            **_step(node, "ok", candidates=len(candidates), duplicate=duplicate),
        }
        if duplicate:
            updates["approval_required"] = True
            updates["approval_reason"] = (
                "A highly similar proposal was found and must be validated "
                "before any grouping or settlement."
            )
        return updates

    # ------------------------------------------------------------------ budget
    def retrieve_budget_context(state: dict[str, Any]) -> dict[str, Any]:
        node = "retrieve_budget_context"
        try:
            proposal = load_proposal(repo, int(state["proposal_id"]))
            budget = load_budget_context(repo, proposal)
        except (ProposalNotFound, MunicipalityNotFound) as exc:
            return _error(node, "BUDGET_UNAVAILABLE", str(exc), status="BLOCKED")
        except Exception as exc:
            return _error(node, "BUDGET_ERROR", str(exc), status="FAILED")
        if budget.category_available_tnd <= 0 or budget.available_tnd <= 0:
            return _error(
                node,
                "BUDGET_EXHAUSTED",
                f"No remaining budget for {budget.category} in {budget.municipality_id}.",
                status="BLOCKED",
            )
        return {
            "budget_context": budget.model_dump(mode="json"),
            "status": WorkflowStatus.BUDGET_RETRIEVED.value,
            **_step(
                node,
                "ok",
                category_available_tnd=budget.category_available_tnd,
                available_tnd=budget.available_tnd,
            ),
        }

    # ------------------------------------------------------------------- cost
    def request_cost_estimate(state: dict[str, Any]) -> dict[str, Any]:
        node = "request_cost_estimate"
        try:
            proposal = load_proposal(repo, int(state["proposal_id"]))
            quantities = state.get("quantities") or {}
            estimate = estimate_cost(
                repo,
                proposal,
                category=state.get("category") or proposal.get("category"),
                quantity=float(quantities.get("value") or 0.0) or None,
                unit=quantities.get("unit") or None,
            )
            budget = state.get("budget_context") or {}
            category_available = float(budget.get("category_available_tnd", 0.0))
            total = float(estimate.total_tnd)
            if total > category_available:
                return _error(
                    node,
                    "BUDGET_EXCEEDED",
                    (
                        f"Cost estimate {total:.2f} TND exceeds the available "
                        f"{budget.get('category', 'category')} envelope "
                        f"{category_available:.2f} TND."
                    ),
                    status="BLOCKED",
                )
        except Exception as exc:
            return _error(node, "COST_ESTIMATE_FAILED", str(exc), status="FAILED")
        return {
            "cost_estimate_id": estimate.id,
            "cost_estimate": estimate.model_dump(mode="json"),
            "budget_exceeded": False,
            "status": WorkflowStatus.COST_ESTIMATED.value,
            **_step(
                node,
                "ok",
                cost_estimate_id=estimate.id,
                total_tnd=estimate.total_tnd,
            ),
        }

    # ------------------------------------------------------------ QF matching
    def calculate_quadratic_funding(state: dict[str, Any]) -> dict[str, Any]:
        node = "calculate_quadratic_funding"
        try:
            proposal = load_proposal(repo, int(state["proposal_id"]))
            allocation = services.funding_for(proposal)
        except Exception as exc:
            return _error(node, "FUNDING_CALCULATION_FAILED", str(exc), status="FAILED")
        warnings = [
            f"Quadratic Funding was capped at the round envelope of "
            f"{allocation.envelope_tnd:.2f} TND."
        ] if allocation.capped else []
        return {
            "funding_round_id": allocation.funding_round_id,
            "funding_allocation_id": allocation.id,
            "funding_allocation": allocation.model_dump(mode="json"),
            "status": WorkflowStatus.FUNDING_ALLOCATED.value,
            "warnings": warnings,
            **_step(
                node,
                "ok",
                allocation_id=allocation.id,
                matching_tnd=allocation.matching_tnd,
                capped=allocation.capped,
            ),
        }

    # -------------------------------------------------------------- inspection
    def analyze_inspection(state: dict[str, Any]) -> dict[str, Any]:
        node = "analyze_inspection"
        try:
            proposal = load_proposal(repo, int(state["proposal_id"]))
            anomaly = analyze_inspection_service(repo, proposal)
        except Exception as exc:
            return _error(node, "INSPECTION_ANALYSIS_FAILED", str(exc), status="FAILED")

        updates: dict[str, Any] = {
            "inspection_event_ids": anomaly.event_ids,
            "anomaly_event_id": anomaly.latest_event_id,
            "anomaly_result": anomaly.model_dump(mode="json"),
            "status": WorkflowStatus.INSPECTION_ANALYZED.value,
            "explanation": anomaly.explanation,
            **_step(
                node,
                "ok",
                events=len(anomaly.event_ids),
                severity=anomaly.severity.value,
                is_anomaly=anomaly.is_anomaly,
            ),
        }
        if anomaly.requires_approval:
            updates["approval_required"] = True
            updates["approval_reason"] = (
                f"Inspection severity {anomaly.severity.value}: "
                f"{anomaly.anomaly_type}."
            )
        return updates

    # ------------------------------------------------------------- eligibility
    def verify_eligibility_node(state: dict[str, Any]) -> dict[str, Any]:
        node = "verify_eligibility"
        try:
            proposal = load_proposal(repo, int(state["proposal_id"]))
            eligibility = verify_eligibility(
                repo,
                proposal,
                citizen_secret=state.get("citizen_secret")
                or settings.default_citizen_secret,
                skill=services.zk_skill,
                election_id=settings.election_id,
            )
        except Exception as exc:
            return _error(node, "ELIGIBILITY_CHECK_FAILED", str(exc), status="FAILED")
        if not eligibility.eligible:
            return {
                "eligibility_status": eligibility.model_dump(mode="json"),
                "eligibility_verified": False,
                "status": WorkflowStatus.INELIGIBLE.value,
                "explanation": f"Voter eligibility failed: {eligibility.reason}.",
                **_step(node, "ineligible", reason=eligibility.reason),
            }
        warnings = []
        if not eligibility.is_zero_knowledge:
            warnings.append(
                "Residency proof is a Merkle commitment, not a zero-knowledge proof."
            )
        return {
            "eligibility_status": eligibility.model_dump(mode="json"),
            "eligibility_verified": True,
            "status": WorkflowStatus.ELIGIBILITY_VERIFIED.value,
            "warnings": warnings,
            **_step(
                node,
                "ok",
                proof_type=eligibility.proof_type.value,
                is_zero_knowledge=eligibility.is_zero_knowledge,
            ),
        }

    # -------------------------------------------------------- approval request
    def request_human_approval(state: dict[str, Any]) -> dict[str, Any]:
        """Persist the approval request before the graph pauses.

        Keeping this side effect in a completed node means the dashboard can
        display the approval ID even while the graph is interrupted.
        """

        node = "request_human_approval"
        if not state.get("approval_required"):
            return {
                "approval_status": ApprovalStatus.NOT_REQUIRED.value,
                "approval_decision": "NOT_REQUIRED",
                **_step(node, "skipped", approval_required=False),
            }
        try:
            proposal = load_proposal(repo, int(state["proposal_id"]))
            approval = request_approval(
                repo,
                state["thread_id"],
                proposal,
                state.get("approval_reason")
                or "Human approval required by the Baladiya-Trust policy.",
            )
        except Exception as exc:
            return _error(node, "APPROVAL_REQUEST_FAILED", str(exc), status="FAILED")

        if approval["status"] == "PENDING":
            return {
                "approval_id": approval["id"],
                "approval_status": "PENDING",
                "status": WorkflowStatus.AWAITING_HUMAN_APPROVAL.value,
                "explanation": (
                    f"Approval request #{approval['id']} is pending: "
                    f"{approval['reason']}"
                ),
                **_step(node, "pending", approval_id=approval["id"]),
            }
        return {
            "approval_id": approval["id"],
            "approval_status": approval["status"],
            "approval_decision": approval["status"],
            "status": (
                WorkflowStatus.APPROVED.value
                if approval["status"] == "APPROVED"
                else WorkflowStatus.REJECTED.value
            ),
            **_step(node, approval["status"].lower(), approval_id=approval["id"]),
        }

    # ----------------------------------------------------------- approval gate
    def human_approval_gate(state: dict[str, Any]) -> dict[str, Any]:
        node = "human_approval_gate"
        if not state.get("approval_required"):
            return {
                "approval_status": ApprovalStatus.NOT_REQUIRED.value,
                "approval_decision": "NOT_REQUIRED",
                **_step(node, "skipped", approval_required=False),
            }

        try:
            approval = repo.get_approval_for_thread(state["thread_id"])
            if approval is None:
                proposal = load_proposal(repo, int(state["proposal_id"]))
                approval = request_approval(
                    repo,
                    state["thread_id"],
                    proposal,
                    state.get("approval_reason")
                    or "Human approval required by the Baladiya-Trust policy.",
                )
        except Exception as exc:
            return _error(node, "APPROVAL_REQUEST_FAILED", str(exc), status="FAILED")

        if approval["status"] in {"APPROVED", "REJECTED"}:
            return {
                "approval_id": approval["id"],
                "approval_status": approval["status"],
                "approval_decision": approval["status"],
                "status": (
                    WorkflowStatus.APPROVED.value
                    if approval["status"] == "APPROVED"
                    else WorkflowStatus.REJECTED.value
                ),
                **_step(node, approval["status"].lower(), approval_id=approval["id"]),
            }

        payload = {
            "approval_id": approval["id"],
            "thread_id": state["thread_id"],
            "proposal_id": state["proposal_id"],
            "reason": approval["reason"],
            "status": "PENDING",
            "message": "A municipal auditor must approve or reject this action.",
        }
        resume_value = interrupt(payload)
        if isinstance(resume_value, dict):
            decision = str(resume_value.get("decision", "")).upper()
            approver_ref = str(
                resume_value.get("approver_ref") or "dashboard-auditor"
            )
            comment = str(resume_value.get("comment", ""))
        else:
            decision = str(resume_value or "").upper()
            approver_ref = "dashboard-auditor"
            comment = "Decision submitted through the dashboard."

        if decision not in {"APPROVED", "REJECTED"}:
            return _error(
                node,
                "INVALID_APPROVAL_DECISION",
                f"Unsupported approval decision: {decision!r}.",
                status="BLOCKED",
            )
        try:
            decided = repo.decide_approval(
                approval["id"], decision, approver_ref, comment
            )
        except ApprovalError as exc:
            return _error(node, "APPROVAL_DECISION_FAILED", str(exc), status="BLOCKED")

        status = (
            WorkflowStatus.APPROVED.value
            if decided["status"] == "APPROVED"
            else WorkflowStatus.REJECTED.value
        )
        return {
            "approval_id": decided["id"],
            "approval_status": decided["status"],
            "approval_decision": decided["status"],
            "approver_ref": approver_ref,
            "status": status,
            "explanation": (
                f"Human approval {decided['status'].lower()} by {approver_ref}."
            ),
            **_step(
                node,
                decided["status"].lower(),
                approval_id=decided["id"],
                approver_ref=approver_ref,
            ),
        }

    # -------------------------------------------------------------- settlement
    def prepare_settlement(state: dict[str, Any]) -> dict[str, Any]:
        node = "prepare_settlement"
        approval = (
            repo.get_approval(int(state["approval_id"]))
            if state.get("approval_id")
            else None
        )
        if state.get("approval_required") and (
            not approval or approval["status"] != "APPROVED"
        ):
            return _error(
                node,
                "APPROVAL_REQUIRED",
                "Settlement is blocked because no APPROVED human decision exists.",
                status="BLOCKED",
            )

        allocation = state.get("funding_allocation") or {}
        amount = float(allocation.get("matching_tnd", 0.0))
        if amount <= 0:
            return _error(
                node,
                "NO_FUNDING_ALLOCATION",
                "No positive Quadratic Funding allocation is available to settle.",
                status="BLOCKED",
            )
        try:
            proposal = load_proposal(repo, int(state["proposal_id"]))
            request = prepare_settlement_request(
                repo,
                thread_id=state["thread_id"],
                proposal=proposal,
                amount_tnd=amount,
                approval=approval,
                approval_required=bool(state.get("approval_required")),
                cost_estimate_id=state.get("cost_estimate_id"),
                funding_allocation_id=state.get("funding_allocation_id"),
            )
            receipt = submit_settlement(services.settlement, request)
            receipt = record_receipt(repo, receipt)
        except ApprovalError as exc:
            return _error(node, "APPROVAL_REQUIRED", str(exc), status="BLOCKED")
        except Exception as exc:
            return _error(node, "SETTLEMENT_FAILED", str(exc), status="FAILED")

        mocked = ["blockchain-receipt"] if receipt.mocked else []
        if receipt.status != "CONFIRMED":
            return {
                "settlement_request_id": request.id,
                "settlement_request": request.model_dump(mode="json"),
                "blockchain_receipt": receipt.model_dump(mode="json"),
                "settlement_status": receipt.status,
                "status": WorkflowStatus.FAILED.value,
                "mocked_components": mocked,
                "errors": [
                    AgentError(
                        code="SETTLEMENT_FAILED",
                        message=receipt.error or "Blockchain settlement failed.",
                        node=node,
                    ).model_dump(mode="json")
                ],
                **_step(node, "failed", receipt_status=receipt.status),
            }
        return {
            "settlement_request_id": request.id,
            "settlement_request": request.model_dump(mode="json"),
            "blockchain_receipt": receipt.model_dump(mode="json"),
            "settlement_status": receipt.status,
            "status": WorkflowStatus.SETTLED.value,
            "mocked_components": mocked,
            **_step(
                node,
                "ok",
                settlement_request_id=request.id,
                mocked=receipt.mocked,
            ),
        }

    # ------------------------------------------------------------------ record
    def record_result(state: dict[str, Any]) -> dict[str, Any]:
        node = "record_result"
        raw_status = str(state.get("status") or WorkflowStatus.FAILED.value)
        if raw_status not in {item.value for item in WorkflowStatus}:
            raw_status = WorkflowStatus.FAILED.value
        errors = [AgentError.model_validate(error) for error in state.get("errors", [])]
        receipt = state.get("blockchain_receipt") or {}
        approval_status = str(
            state.get("approval_status") or ApprovalStatus.NOT_REQUIRED.value
        )
        if approval_status not in {item.value for item in ApprovalStatus}:
            approval_status = ApprovalStatus.NOT_REQUIRED.value
        if approval_status == ApprovalStatus.PENDING.value:
            raw_status = WorkflowStatus.AWAITING_HUMAN_APPROVAL.value
        explanation = _build_explanation(state, raw_status)
        result = AgentResult(
            thread_id=state["thread_id"],
            proposal_id=int(state["proposal_id"]),
            status=WorkflowStatus(raw_status),
            current_step=node,
            cost_estimate_id=state.get("cost_estimate_id"),
            funding_allocation_id=state.get("funding_allocation_id"),
            anomaly_event_id=state.get("anomaly_event_id"),
            approval_required=bool(state.get("approval_required")),
            approval_id=state.get("approval_id"),
            approval_status=ApprovalStatus(approval_status),
            settlement_request_id=state.get("settlement_request_id"),
            tx_hash=receipt.get("tx_hash") or None,
            explanation=explanation,
            errors=errors,
            warnings=list(dict.fromkeys(state.get("warnings", []))),
            steps_count=len(state.get("steps", [])) + 1,
            mocked_components=list(dict.fromkeys(state.get("mocked_components", []))),
        )
        payload = result.model_dump(mode="json")
        repo.save_record(state["thread_id"], payload)
        return {
            "status": raw_status,
            "explanation": explanation,
            "final_result": payload,
            **_step(node, raw_status.lower(), errors=len(errors)),
        }

    return {
        "parse_proposal": parse_proposal,
        "clarify_proposal": clarify_proposal,
        "cluster_similar_proposals": cluster_similar_proposals,
        "retrieve_budget_context": retrieve_budget_context,
        "request_cost_estimate": request_cost_estimate,
        "calculate_quadratic_funding": calculate_quadratic_funding,
        "analyze_inspection": analyze_inspection,
        "verify_eligibility": verify_eligibility_node,
        "request_human_approval": request_human_approval,
        "human_approval_gate": human_approval_gate,
        "prepare_settlement": prepare_settlement,
        "record_result": record_result,
    }


def _build_explanation(state: dict[str, Any], status: str) -> str:
    errors = state.get("errors", [])
    if status == WorkflowStatus.AWAITING_HUMAN_APPROVAL.value:
        return (
            f"Approval request #{state.get('approval_id')} is pending. "
            f"Reason: {state.get('approval_reason', 'policy gate')}."
        )
    if status == WorkflowStatus.SETTLED.value:
        receipt = state.get("blockchain_receipt") or {}
        suffix = (
            " Receipt is a FIXTURE and is not a real blockchain transaction."
            if receipt.get("mocked")
            else " Receipt comes from the configured blockchain service."
        )
        return (
            f"Settlement request #{state.get('settlement_request_id')} was "
            f"{receipt.get('status', 'submitted').lower()} for "
            f"{state.get('funding_allocation', {}).get('matching_tnd', 0)} TND."
            f"{suffix}"
        )
    if errors:
        first = errors[0]
        return f"Workflow stopped at {first.get('node')}: {first.get('code')} - {first.get('message')}"
    if status == WorkflowStatus.NEEDS_CLARIFICATION.value:
        return state.get("clarification_question") or "Additional information is required."
    if status == WorkflowStatus.REJECTED.value:
        return "The human approver rejected the settlement."
    if status == WorkflowStatus.INELIGIBLE.value:
        return state.get("explanation") or "Voter eligibility verification failed."
    return (
        state.get("explanation")
        or f"Workflow completed with status {status} at {state.get('current_step')}."
    )
