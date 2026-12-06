# Workflow execution guide

## 1. Prerequisites

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Optional but recommended for the real files added by Student 3:

```bash
pip install -r requirements-agent.txt
pytest -q
```

## 2. Demo (memory checkpointer, deterministic mock LLM, fixture blockchain)

```bash
python -m agent.baladiya.cli demo
```

Expected sequence:

1. Proposal **21** (HIGH inspection anomaly, 23-point lag) stops at
   `AWAITING_HUMAN_APPROVAL`; no settlement exists.
2. The demo resumes with `APPROVED`; the graph continues to
   `prepare_settlement` and ends `SETTLED`. The receipt is marked
   `mocked=true` / `provenance=fixture`.
3. Proposal **18** (clean inspection) settles without human approval.
4. `mocked_components` lists `groq-llm` and `blockchain-receipt`.

## 3. Manual run / approval

```bash
python -m agent.baladiya.cli run --proposal 21 --thread baladiya-demo-001
python -m agent.baladiya.cli status --thread baladiya-demo-001
python -m agent.baladiya.cli resume --thread baladiya-demo-001 --decision APPROVED
```

## 4. PostgreSQL

```bash
docker compose up -d db
set BALADIYA_CHECKPOINT_BACKEND=postgres
python -m agent.baladiya.cli run --proposal 21 --thread baladiya-pg-001 --backend postgres
python -m agent.baladiya.cli resume --thread baladiya-pg-001 --decision APPROVED --backend postgres
```

See `docs/CHECKPOINTING.md`.

## 5. Groq

```bash
set GROQ_API_KEY=gsk_...
set GROQ_MODEL=llama-3.3-70b-versatile
set BALADIYA_LLM_MODE=auto
```

Without a key, or with `BALADIYA_LLM_MODE=mock`, the deterministic mock is used
and labelled. A provider error/timeout/rate limit falls back to the mock with
the error in `fallback_reason` and a warning in the workflow result. The LLM
never supplies cost, QF, anomaly, eligibility, approval or blockchain data.

## 6. MCP server

```bash
python -m mcp_server.baladiya_treasury_mcp
```

See `docs/MCP_SERVER.md` for resources, tools and prompts.

## 7. Routing summary

```text
parse_proposal
 ├─ invalid ─────────────────────────────────────────────► record_result
 ├─ missing quantity ─► clarify_proposal ─► parse (retry) ─► record_result
 └─ ok
     └► cluster_similar_proposals
         └► retrieve_budget_context
             ├─ exhausted ────────────────────────────────► record_result
             └► request_cost_estimate
                 ├─ over budget ───────────────────────────► record_result
                 └► calculate_quadratic_funding
                     ├─ calculation error ─────────────────► record_result
                     └► analyze_inspection
                         └► verify_eligibility
                             ├─ ineligible ────────────────► record_result
                             └► request_human_approval
                                 ├─ not required ──────────► human_approval_gate
                                 └─ PENDING ───────────────► human_approval_gate
                                                              │ interrupt()
                                                              ▼
                                                    resume APPROVED → prepare_settlement → record_result
                                                    resume REJECTED → record_result
```

## 8. Tests

```bash
pytest -q                                      # 53 passed, 1 skipped (PostgreSQL)
pytest tests/test_checkpoint_postgres.py -q    # with BALADIYA_TEST_DATABASE_URL
pytest tests/test_mcp.py -q                    # real FastMCP protocol calls
```

## 9. Troubleshooting

| Symptom | Cause / action |
| :--- | :--- |
| `PostgreSQL checkpointing was explicitly requested but could not be initialised` | Database not running or wrong `BALADIYA_DATABASE_URL`; start the `db` service or use `--backend memory`. |
| `AWAITING_HUMAN_APPROVAL` never changes | Resume with `python -m agent.baladiya.cli resume --thread ... --decision APPROVED` or a dashboard decision. |
| `SETTLEMENT_FAILED` | Student 4 endpoint returned an error/invalid hash; inspect `errors[0].message`. |
| `BUDGET_EXCEEDED` | Deterministic estimate exceeds the category envelope; increase the envelope or revise the proposal. |
| `INELIGIBLE` | Citizen secret not in the registry or nullifier already used. |
| Mock warnings | `GROQ_API_KEY` missing or `BALADIYA_SETTLEMENT_URL` missing; set the env vars for real components. |
