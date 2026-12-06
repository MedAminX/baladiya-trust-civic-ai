# Integration contracts — Students 1, 2, 4 and 5

The current implementation uses a clearly identified fixture repository because
the starter template has no runnable Django project. The interfaces below are
the stable contracts to wire to the real components. The fixture adapter is
`agent.baladiya.data_source.InMemoryRepository`; the port is
`RepositoryPort`.

---

## Student 1 — Django backend

### Proposal hand-off

The agent receives:

```json
{
  "proposal_id": 21,
  "thread_id": "baladiya-demo-001",
  "proposal_text": "optional override; otherwise Django is the source of truth",
  "proposal_source": "django"
}
```

Django must expose at least:

| Method | Path (proposal) | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/proposals/{id}/` | title/description, language, category, municipality, zone, quantity/unit |
| `POST` | `/api/proposals/{id}/agent-runs/` | persist the `AgentResult` |
| `GET` | `/api/agent-runs/{thread_id}/` | dashboard polling fallback |

Replace `InMemoryRepository` with a `DjangoRepository` implementing
`agent.baladiya.data_source.RepositoryPort`:

* `get_proposal`, `list_proposals`, `get_budget`, `get_funding_round`,
  `get_contributions`, `get_inspections`, `get_registry_secrets`,
  `get_category_envelope`, `get_policy`;
* `save_cost_estimate`, `save_allocation`, `create_approval`,
  `decide_approval`, `create_settlement`, `save_receipt`, `save_record`.

The agent stores only IDs/references. `submitted_by_ref` must be a pseudonymous
reference, not an e-mail, phone number or national ID.

### Human approval

* Approval request: `POST /api/approvals/` with `thread_id`, `proposal_id`,
  `reason`; returns `{id, status: "PENDING", requested_at}`.
* Decision: `POST /api/approvals/{id}/decision/` with
  `{decision: "APPROVED"|"REJECTED", approver_ref, comment}`.
* The agent re-reads the decision and resumes the LangGraph thread with
  `Command(resume={decision, approver_ref, comment})`.
* A settlement must be impossible while the approval is `PENDING` or
  `REJECTED`.

---

## Student 2 — gRPC / ML

### Inspection event

```json
{
  "id": 101,
  "proposal_id": 21,
  "event_ref": "INSP-2026-0101",
  "inspected_at": "2026-12-04T15:30:00+01:00",
  "progress_pct": 42.0,
  "disbursed_pct": 65.0,
  "lag_pct": 23.0,
  "z_score": 2.4,
  "model_score": 0.71,
  "is_anomaly": true,
  "severity": "HIGH",
  "anomaly_type": "PROGRESS_LAG",
  "reasons": ["Declared progress 42% vs disbursed 65%: 23-point lag."],
  "evidence_refs": ["photo-sha256-9e21", "geo-35.1679-8.8371"],
  "method": "rules+isolation-forest",
  "provenance": "grpc-ml"
}
```

* `severity` ∈ `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`.
* `HIGH` / `CRITICAL` set `approval_required=true` in the agent.
* The agent reads by `proposal_id`; multiple events are allowed and the latest
  event is exposed as `anomaly_event_id`.
* The agent never computes or alters the anomaly score.

---

## Student 4 — Blockchain

### Settlement request (agent → blockchain)

```json
{
  "id": 1,
  "thread_id": "baladiya-demo-001",
  "proposal_id": 21,
  "approval_id": 1,
  "cost_estimate_id": 1,
  "funding_allocation_id": 1,
  "amount_tnd": 1220.025,
  "currency": "TND",
  "recipient_ref": "municipality-treasury-KAS",
  "status": "PREPARED",
  "commitment": "0x…sha256 of the canonical settlement payload…",
  "created_at": "2026-12-06T10:09:55+00:00"
}
```

`approval_id = 0` means human approval was not required by policy (amount below
the 50 000 TND threshold and no anomaly/duplicate flag).

### Eligibility / privacy output (Skill 3 → Student 4)

```json
{
  "eligible": true,
  "proposal_id": 21,
  "municipality_id": "KAS",
  "proof_type": "salted-sha256-merkle-membership",
  "is_zero_knowledge": false,
  "commitment": "0x…",
  "nullifier": "0x…",
  "registry_root": "0x…",
  "merkle_path": ["0x…", "0x…"],
  "nullifier_used": false,
  "caveat": "Not a zk-SNARK/zk-STARK proof; a real circuit must replace it."
}
```

Student 4 and Student 3 must agree on the final circuit/commitment and nullifier
domain. Until then the implementation is a Merkle commitment, **not ZK**.

### Blockchain receipt (blockchain → agent)

```json
{
  "settlement_request_id": 1,
  "tx_hash": "0x…64 hex chars…",
  "status": "CONFIRMED",
  "block_number": 1024,
  "chain_id": 31337,
  "contract_address": "0x…",
  "provenance": "blockchain",
  "mocked": false,
  "confirmed_at": "2026-12-06T10:10:02+00:00",
  "error": ""
}
```

Set `BALADIYA_SETTLEMENT_URL` to enable the HTTP adapter. Invalid hashes,
failed transactions, timeouts and non-2xx responses are returned as `FAILED`
with a non-invented error message. Without a URL the fixture adapter returns a
receipt with `mocked=true`, `provenance="fixture"` and `block_number=null`.

---

## Student 5 — Dashboard / real-time

Poll:

```python
GET /api/agent-runs/{thread_id}/  # or agent.baladiya.api.get_workflow_status
```

Stream event:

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

Required dashboard fields: `thread_id`, `current_step`, `status`,
`approval_required`, `approval_status`, `explanation`, `errors`,
`mocked_components`. The dashboard must display fixture/mock warnings.
