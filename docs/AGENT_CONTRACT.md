# Baladiya-Trust Agent Contract (Student 3)

**Contract version:** 1.0  
**Branch:** `feature/ai-mcp`  
**Owner:** Student 3 (LangGraph / Groq / MCP / Skills)  
**Status:** frozen for integration on 5 December 2026 (per the project timeline)

This document is the interface between the orchestration layer and the Django
backend (Student 1), the gRPC/ML service (Student 2), the blockchain layer
(Student 4) and the dashboard (Student 5).

---

## 1. Entry point

```python
from agent.baladiya.dependencies import BaladiyaServices
from agent.baladiya.graph import create_runtime, run_workflow, resume_workflow

services = BaladiyaServices.create()          # reads environment variables
with create_runtime(services) as runtime:      # PostgreSQL or MemorySaver
    state = run_workflow(
        runtime,
        proposal_id=21,
        thread_id="baladiya-demo-001",
        proposal_source="django",
    )
    # state["__interrupt__"] is present when human approval is required
    state = resume_workflow(
        runtime,
        thread_id="baladiya-demo-001",
        decision="APPROVED",
        approver_ref="auditor-kasserine-01",
    )
```

The graph is a real LangGraph `StateGraph`, not a sequence of `if` statements.
Thread-level checkpoints are keyed by `configurable.thread_id`.

---

## 2. Typed state

`agent.baladiya.state.AgentState` is a `TypedDict` with accumulating lists.
Personal data is never copied into the state: only proposal IDs, pseudonymous
references, hashes, amounts and statuses are stored.

| Group | Fields |
| :--- | :--- |
| Identity | `thread_id`, `proposal_id`, `proposal_text`, `proposal_source`, `municipality_id`, `citizen_secret` (ephemeral) |
| Parsed proposal | `language`, `category`, `zone`, `quantities`, `parsed_proposal`, `llm_provider`, `llm_model`, `llm_is_mock`, `llm_warnings` |
| Clarification | `requires_clarification`, `clarification_question`, `clarification_attempts`, `clarification_response`, `max_clarification_attempts` |
| Similarity | `similar_candidates`, `candidate_duplicate` |
| Budget / cost | `budget_context`, `cost_estimate_id`, `cost_estimate`, `budget_exceeded` |
| Quadratic Funding | `funding_round_id`, `funding_allocation_id`, `funding_allocation` |
| ML / inspection | `inspection_event_ids`, `anomaly_result`, `anomaly_event_id` |
| Eligibility | `eligibility_status`, `eligibility_verified` |
| Approval | `approval_required`, `approval_reason`, `approval_id`, `approval_status`, `approval_decision`, `approver_ref` |
| Settlement | `settlement_request_id`, `settlement_request`, `blockchain_receipt`, `settlement_status` |
| Bookkeeping | `status`, `current_step`, `explanation`, `final_result`, `started_at`, `updated_at`, `steps`, `errors`, `warnings`, `mocked_components` |

Reducer fields (`steps`, `errors`, `warnings`, `mocked_components`) are
`Annotated[list, operator.add]`.

---

## 3. Nodes and routing

| Node | Responsibility |
| :--- | :--- |
| `parse_proposal` | Validate the proposal, normalise Derja/French, detect language/category, extract quantity, request clarification if needed |
| `clarify_proposal` | Correction loop: append the citizen clarification and re-parse, or stop with `NEEDS_CLARIFICATION` |
| `cluster_similar_proposals` | Skill 1 candidates; a similarity ≥ 0.85 marks the workflow approval-required |
| `retrieve_budget_context` | Municipal + category envelope; blocks when exhausted |
| `request_cost_estimate` | Deterministic estimate from the documented rate table; blocks if the category budget is exceeded |
| `calculate_quadratic_funding` | Skill 2 matching in integer millimes; caps at the funding-round envelope |
| `analyze_inspection` | Retrieves Student 2 inspection events; HIGH/CRITICAL anomaly marks approval-required |
| `verify_eligibility` | Skill 3 Merkle commitment + nullifier; blocks settlement if ineligible |
| `request_human_approval` | Persists the PENDING approval before the interrupt |
| `human_approval_gate` | LangGraph `interrupt()`; resumes with `Command(resume={...})` |
| `prepare_settlement` | Builds the settlement request (approval mandatory) and calls the settlement adapter |
| `record_result` | Builds the stable `AgentResult` contract and persists it |

Conditional edges cover: invalid proposal, missing information, budget errors,
cost errors, funding errors, detected anomalies, approval required/rejected and
settlement success/failure.

---

## 4. Final result contract

```json
{
  "contract_version": "1.0",
  "thread_id": "baladiya-demo-001",
  "proposal_id": 21,
  "status": "AWAITING_HUMAN_APPROVAL",
  "current_step": "request_human_approval",
  "cost_estimate_id": 1,
  "funding_allocation_id": 1,
  "anomaly_event_id": 101,
  "approval_required": true,
  "approval_id": 1,
  "approval_status": "PENDING",
  "settlement_request_id": null,
  "tx_hash": null,
  "explanation": "Approval request #1 is pending: Inspection severity HIGH: PROGRESS_LAG.",
  "errors": [],
  "warnings": ["LLM provider=mock: GROQ_API_KEY is not configured; deterministic mock used."],
  "steps_count": 8,
  "mocked_components": ["groq-llm"],
  "generated_at": "2026-12-06T10:09:55+00:00"
}
```

Statuses: `RECEIVED`, `PARSED`, `NEEDS_CLARIFICATION`, `INVALID_PROPOSAL`,
`CLUSTERED`, `BUDGET_RETRIEVED`, `COST_ESTIMATED`, `FUNDING_ALLOCATED`,
`INSPECTION_ANALYZED`, `ELIGIBILITY_VERIFIED`, `AWAITING_HUMAN_APPROVAL`,
`APPROVED`, `REJECTED`, `SETTLEMENT_PREPARED`, `SETTLED`, `INELIGIBLE`,
`BLOCKED`, `FAILED`.

Error codes include `PROPOSAL_NOT_FOUND`, `INVALID_PROPOSAL`,
`BUDGET_EXHAUSTED`, `BUDGET_EXCEEDED`, `COST_ESTIMATE_FAILED`,
`FUNDING_CALCULATION_FAILED`, `INSPECTION_ANALYSIS_FAILED`,
`ELIGIBILITY_CHECK_FAILED`, `APPROVAL_REQUIRED`, `APPROVAL_DECISION_FAILED`,
`SETTLEMENT_FAILED`, `NO_FUNDING_ALLOCATION`.

---

## 5. Reading status from the dashboard

```python
from agent.baladiya.api import get_workflow_status, event_payload

with create_runtime(services) as runtime:
    status = get_workflow_status(runtime, "baladiya-demo-001")
```

This returns the same `AgentResult` even when the graph is interrupted.
`event_payload(status)` produces the SSE/WebSocket event:

```json
{
  "event": "baladiya.workflow.updated",
  "thread_id": "baladiya-demo-001",
  "proposal_id": 21,
  "status": "AWAITING_HUMAN_APPROVAL",
  "current_step": "request_human_approval",
  "approval_required": true,
  "approval_status": "PENDING",
  "explanation": "Approval request #1 is pending: ...",
  "error_count": 0,
  "emitted_at": "2026-12-06T10:09:55+00:00"
}
```

---

## 6. Mock / real provenance

Every mocked component is explicit:

* `llm_provider = "mock"`, `llm_is_mock = true`, and a warning are present when
  Groq is not configured, intentionally mocked, or fails.
* `mocked_components` contains `"groq-llm"` and/or `"blockchain-receipt"` when
  the corresponding component is a fixture.
* A fixture blockchain receipt has `provenance = "fixture"`, `mocked = true`
  and `block_number = null`; it is never presented as a real transaction.
* Eligibility always reports `is_zero_knowledge = false` and a caveat for the
  Merkle commitment scheme.
