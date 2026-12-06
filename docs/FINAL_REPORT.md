# Student 3 final report — LangGraph, Groq, FastMCP and Skills

**Track:** 4 — Baladiya-Trust (participatory municipal budgeting & public works)  
**Branch:** `feature/ai-mcp`  
**Scope:** orchestration, persistence, LLM integration, MCP server, three Skills,
tests, integration contracts.

> The official private team repository was not reachable from this machine (no
> URL/credentials were provided; only the public starter template was
> available). This work is therefore committed on a local `feature/ai-mcp`
> branch created from the public starter template, ready to push/PR to the
> team repository once Student 1 supplies access. No new repository was
> created and no other student's branch was modified.

---

## 1. Architecture

```text
Django (Student 1) ── proposal_id ─┐
Dashboard (Student 5) ── thread_id ─┤
                                    ▼
                     LangGraph StateGraph (12 nodes)
     parse → cluster → budget → cost → QF → inspection → eligibility
          → approval request → human approval gate (interrupt)
          → settlement preparation → record result
        │                │                 │
        ▼                ▼                 ▼
  Skill 1 Darja    Skill 2 QF        Skill 3 ZK-style residency
        │                │                 │
        └──────────► FastMCP BaladiyaTreasuryMCP ◄──── Students 1/2/4/5
                     (resources, tools, prompts)
```

* Real `langgraph.graph.StateGraph`, compiled with `PostgresSaver` or the
  explicit `MemorySaver` fallback.
* Typed `AgentState` (`TypedDict`, reducer lists).
* Pydantic contracts for proposals, budgets, costs, allocations, inspections,
  eligibility, approvals, settlement requests, receipts and the final result.
* Deterministic domain services shared with the MCP server; the LLM is only an
  interpreter.

## 2. State schema

See `docs/AGENT_CONTRACT.md` §2. IDs and references are stored instead of
citizen data; the citizen secret is ephemeral and never returned by a Skill.

## 3. Nodes

| Node | Responsibility |
| :--- | :--- |
| `parse_proposal` | validation, Derja/French normalisation, category, quantity, LLM interpretation |
| `clarify_proposal` | correction loop for missing information |
| `cluster_similar_proposals` | Skill 1 candidate ranking (no auto-merge) |
| `retrieve_budget_context` | municipal/category envelope |
| `request_cost_estimate` | deterministic rate-table estimate |
| `calculate_quadratic_funding` | Skill 2 integer-millime QF |
| `analyze_inspection` | Student 2 anomaly/severity retrieval |
| `verify_eligibility` | Skill 3 Merkle membership + nullifier |
| `request_human_approval` | persist PENDING approval before the pause |
| `human_approval_gate` | LangGraph `interrupt()` / `Command(resume=...)` |
| `prepare_settlement` | approval check, settlement request, adapter call |
| `record_result` | stable `AgentResult` + persistence |

Conditional routes cover invalid proposals, missing information, budget/cost
errors, funding errors, anomalies, approval required/rejected and settlement
failure.

## 4. MCP server

`BaladiyaTreasuryMCP` exposes 4 resources, 8 tools and 6 prompts; see
`docs/MCP_SERVER.md`. Settlement preparation is blocked unless a human decision
is `APPROVED`; there is no settlement-execution tool.

## 5. Skills

* `DarjaProposalClustererSkill` — normalisation, category, candidate IDs,
  `auto_merge=false`.
* `QuadraticFundingMathSkill` — deterministic integer-millime QF with envelope
  and contributor caps, unit-tested edge cases.
* `ZKSoulboundResidencyVoterSkill` — salted Merkle commitment + nullifier,
  explicitly **not** a real ZK proof.

See `docs/SKILLS.md`.

## 6. Groq

* Key from `GROQ_API_KEY` only; never hard-coded.
* Model from `GROQ_MODEL` (default `llama-3.3-70b-versatile`), timeout/retries
  configurable.
* JSON output validated by `ProposalUnderstanding`; a summary containing money
  or transaction data is rejected.
* No key / `BALADIYA_LLM_MODE=mock` / provider failure → labelled deterministic
  mock; the workflow records `groq-llm` in `mocked_components` and a warning.
* The LLM cannot produce costs, QF results, ML scores, eligibility, approvals,
  transaction hashes or settlement confirmations; those come from deterministic
  services or the configured external service.

## 7. PostgreSQL checkpointing

`langgraph-checkpoint-postgres` + `psycopg` with `BALADIYA_DATABASE_URL`.
`postgres` mode fails loudly; `auto` falls back to MemorySaver with a warning.
A real restart test is in `tests/test_checkpoint_postgres.py`; see
`docs/CHECKPOINTING.md`.

## 8. Actual test results

Command:

```bash
pytest -q
```

Result on 2026-12-06 (Windows, Python 3.14.3, langgraph 1.2.25, mcp 1.30.0):

```text
53 passed, 1 skipped in 1.48s
```

The skipped test is the PostgreSQL-only restart test. It was run separately
against a real PostgreSQL 16 container:

```text
tests/test_checkpoint_postgres.py .  [1 passed in 2.35s]
```

Coverage includes: state validation, each Skill, QF edge cases, every node,
routing outcomes, workflow execution, approval rejection, ineligibility,
settlement failure, Groq mock/real/fallback, MCP resources/tools/prompts, and
checkpoint restart/resume.

## 9. Real execution trace (abridged)

```text
AWAITING_HUMAN_APPROVAL  proposal 21  cost_estimate=1  allocation=1
  anomaly_event=101  approval_id=1  mocked_components=["groq-llm"]
resume APPROVED
SETTLED                  proposal 21  settlement=1
  tx_hash=0xc2ff…23cb4  approval_status=APPROVED
  explanation="Settlement request #1 was confirmed for 1220.025 TND.
              Receipt is a FIXTURE and is not a real blockchain transaction."
```

## 10. Known limitations / mocked components

* **No private team repo access** in this environment; work is local on
  `feature/ai-mcp` from the public starter template.
* **Fixture data source** (municipalities, proposals, budgets, contributions,
  inspections, registry secrets) until Student 1/2 adapters are wired.
* **Groq** was not called for real (no key); all tests exercise the mock and a
  fake provider. Real responses are labelled only when actually returned.
* **Blockchain receipt** is a fixture unless `BALADIYA_SETTLEMENT_URL` is set;
  fixture receipts are marked `mocked=true`/`provenance=fixture` and have no
  block number.
* **Eligibility is not zero-knowledge**; it is a Merkle commitment with a
  nullifier. Student 4 must provide the real circuit.
* **QF integer-isqrt** is the canonical allocation for reproducibility with an
  integer contract; the exact Decimal value is informational.
* The starter template has no `settings.py`/Django app wiring; the agent is a
  standalone package that Student 1 can mount behind Django.

## 11. Integration

* Student 1: `docs/INTEGRATION_CONTRACTS.md` §1 (proposal hand-off, approvals,
  `RepositoryPort`).
* Student 2: §2 (inspection event and anomaly format).
* Student 4: §3 (settlement request, eligibility output, receipt, failures).
* Student 5: §4 (thread status, event payload).

## 12. Git

Branch: `feature/ai-mcp`  
Base: public starter `main` (the private `integration` branch was not
accessible).

| Commit | Scope |
| :--- | :--- |
| `f3d8719` | typed contracts, state and deterministic services |
| `5dc39cf` | the three mandatory Skills |
| `4fc5cc6` | LangGraph workflow, approval interrupt and CLI |
| `e4455c0` | `BaladiyaTreasuryMCP` FastMCP server |
| `aa31bca` | unit, workflow, MCP and PostgreSQL checkpoint tests |
| `8342994` | report, contracts, skills, MCP and checkpointing guides |

(The documentation commit that records these hashes is the tip of the branch;
verify with `git log --oneline feature/ai-mcp`.)

Push/PR procedure once access is available:

```bash
git remote add team <private-repo-url>
git fetch team
git rebase team/integration
git push -u team feature/ai-mcp
# open a Pull Request targeting integration (never main)
```
