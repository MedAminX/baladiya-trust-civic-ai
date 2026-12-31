# AGENTS.md — Baladiya-Trust (Student 3)

Progressive context for any human or AI agent working on this module.

## Entry points

| Command | Purpose |
| :--- | :--- |
| `python -m agent.baladiya.cli demo` | full interrupt → approval → settlement demo (memory) |
| `python -m agent.baladiya.cli run --proposal 21 --thread X` | start one workflow |
| `python -m agent.baladiya.cli status --thread X` | read the checkpointed status |
| `python -m agent.baladiya.cli resume --thread X --decision APPROVED` | human decision |
| `python -m mcp_server.baladiya_treasury_mcp` | `BaladiyaTreasuryMCP` over stdio |
| `pytest -q` | unit + integration tests |

## Source map

| Path | Responsibility |
| :--- | :--- |
| `agent/baladiya/state.py` | typed LangGraph state |
| `agent/baladiya/nodes.py` | 12 workflow nodes |
| `agent/baladiya/graph.py` | StateGraph, routing, PostgreSQL/Memory checkpointer |
| `agent/baladiya/skills/` | the three mandatory Skills |
| `agent/baladiya/services.py` | deterministic domain logic shared with MCP |
| `agent/baladiya/data_source.py` | fixture repository / integration port |
| `agent/baladiya/llm.py` | Groq client + explicit mock mode |
| `agent/baladiya/settlement.py` | HTTP or labelled fixture settlement adapter |
| `agent/baladiya/api.py` | dashboard projection + SSE event |
| `mcp_server/baladiya_treasury_mcp.py` | `BaladiyaTreasuryMCP` |
| `tests/` | pytest suite |
| `docs/` | contracts, skills, MCP, checkpointing, final report |

## Hard rules

1. The LLM never produces costs, QF results, anomaly scores, eligibility,
   approvals, transaction hashes or settlement confirmations.
2. No settlement without an `APPROVED` human decision when policy requires it.
3. Mock responses are always labelled (`is_mock`, `mocked_components`,
   `provenance`); never present a fixture as a real Groq/blockchain result.
4. Never claim PostgreSQL if the runtime fell back to `MemorySaver`; check
   `runtime.backend` / `runtime.health()`.
5. Keep citizen secrets and PII out of state, MCP outputs, docs and logs.
6. Do not modify other students' modules or branches.
