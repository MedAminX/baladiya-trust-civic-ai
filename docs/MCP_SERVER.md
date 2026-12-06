# BaladiyaTreasuryMCP — FastMCP server

**Server name (exact):** `BaladiyaTreasuryMCP`  
**Module:** `mcp_server.baladiya_treasury_mcp`  
**Transport:** stdio (default `mcp.run()`)

```bash
python -m mcp_server.baladiya_treasury_mcp
```

Interactive inspector:

```bash
npx @modelcontextprotocol/inspector python -m mcp_server.baladiya_treasury_mcp
```

The server imports the same Skills and domain services as the LangGraph agent,
so a tool call and an agent node return the same deterministic value.

---

## Resources

| URI | Returns |
| :--- | :--- |
| `baladiya://municipality/{code}/budget` | annual/committed/available TND and category envelopes |
| `baladiya://funding-rounds/{round_id}` | round status, matching envelope, contributor cap |
| `baladiya://projects/{proposal_id}/status` | public project/proposal status, no PII |
| `baladiya://policy/public-works` | Track 4 approval, privacy and matching rules |

Resources return JSON serialised from the fixture repository (provenance
`fixture`). Student 1 can swap the repository without changing the URIs.

---

## Tools

| Tool | Description |
| :--- | :--- |
| `search_similar_proposals` | Skill 1 candidates; always `auto_merge=false` |
| `get_budget_context` | deterministic municipal/category budget context |
| `request_cost_estimate` | deterministic cost from the rate table |
| `calculate_quadratic_funding` | integer-millime QF, capped by envelope |
| `get_inspection_anomaly` | Student 2 inspection/anomaly result |
| `check_eligibility` | Skill 3 Merkle commitment + nullifier (not ZK) |
| `request_human_approval` | creates a `PENDING` approval; cannot self-approve |
| `prepare_settlement_request` | **requires APPROVED approval**; only prepares, never submits |

There is deliberately **no** tool that executes a transfer or bypasses the
human approval gate. `prepare_settlement_request` returns
`{"status": "BLOCKED", "reason": ...}` while the approval is `PENDING` or
`REJECTED`.

### Example

```python
# Python MCP client (or the inspector)
await session.call_tool(
    "calculate_quadratic_funding",
    {"contributions_tnd": [1, 1, 1], "envelope_tnd": 100},
)
# matching_millimes = 5649 (integer-isqrt allocation)
```

---

## Prompts

| Prompt | Purpose |
| :--- | :--- |
| `understand_proposal` | interpret Derja/French text without inventing figures |
| `explain_similar_candidates` | explain candidate links and required validation |
| `explain_cost_estimate` | explain the deterministic estimate line by line |
| `explain_funding_allocation` | explain the QF result and envelope cap |
| `summarize_inspection_anomaly` | auditor summary from the ML result |
| `prepare_approval_summary` | one-page human approval summary |

Prompts contain strict instructions not to compute or invent costs, QF amounts,
anomaly scores, eligibility, approvals or transaction hashes.

---

## Tests

```bash
pytest tests/test_mcp.py -q
```

The tests exercise the real FastMCP protocol methods
(`list_tools`, `list_resources`, `list_prompts`, `call_tool`, `read_resource`,
`get_prompt`) under the installed `mcp` SDK. They verify:

* the exact server name;
* all 8 tools and 6 prompts are registered;
* QF determinism and budget/cost resources;
* `auto_merge=false`;
* settlement blocked without an approved decision;
* the citizen secret never appears in the eligibility output.
