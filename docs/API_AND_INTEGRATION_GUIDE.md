# Baladiya-Trust (Track 4) — REST API & Cross-Team Integration Guide

## 1. Official Stakeholder Roles (`StakeholderUser.Role`)
- `COOP_MEMBER`: Citizen / Field Operator (submits proposals, casts quadratic votes, views public projects).
- `REGIONAL_AUDITOR`: Municipal / Regional Auditor (reviews clusters, runs cost/QF calculations, submits inspections, approves tranches).
- `NATIONAL_ADMIN`: Governorate / National Ministry Admin (full administrative control, rejects sensitive approvals).
- `AGENT_SERVICE`: Autonomous LangGraph Agent & FastMCP service account.

## 2. REST API Endpoints (`/api/`)

### Authentication & Profile
| Method | Endpoint | Access | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/auth/register/` | Public | Register a citizen/auditor and compute residency commitment hash |
| `POST` | `/api/auth/login/` | Public | Obtain JWT `access` & `refresh` tokens with `role`, `governorate`, `municipality_id`, `wallet_address` claims |
| `POST` | `/api/auth/refresh/` | Public | Refresh expired JWT access token |
| `GET / PATCH` | `/api/auth/me/` | Authenticated | View or update current stakeholder profile |

### Track 4 Domain Resources (`/api/v1/`)
| Resource | Endpoint | Custom Actions & Query Filters |
| :--- | :--- | :--- |
| Governorates | `/api/v1/governorates/` | Standard CRUD |
| Municipalities | `/api/v1/municipalities/` | `?governorate=Kasserine` |
| Municipal Budgets | `/api/v1/budgets/` | `?municipality_id=1&fiscal_year=2026` |
| Proposal Clusters | `/api/v1/proposal-clusters/` | Standard CRUD |
| Citizen Proposals | `/api/v1/proposals/` | `?municipality_id=1&status=SUBMITTED&category=ROADS` |
| Darja Webhook | `POST /api/v1/darja-intent/` | Creates `PublicWorkProposal` + initial `AgentLoopExecution` |
| Cost Estimates | `/api/v1/cost-estimates/` | `POST /api/v1/cost-estimates/{id}/recalculate/` |
| Cost Estimate Lines | `/api/v1/cost-estimate-lines/` | Auto-recalculates parent estimate on create/update/delete |
| Funding Rounds | `/api/v1/funding-rounds/` | `POST /api/v1/funding-rounds/{id}/calculate-allocations/` |
| Quadratic Votes | `/api/v1/quadratic-votes/` | `GET`, `POST` (computes deterministic `sqrt(contribution)`) |
| Funding Allocations | `/api/v1/funding-allocations/` | Read-only ranked results |
| Public-Work Projects | `/api/v1/projects/` | `?municipality_id=1&status=IN_PROGRESS` |
| Project Milestones | `/api/v1/milestones/` | Standard CRUD |
| Inspection Events | `/api/v1/inspections/` | Ingests Contract 5.1; updates progress & runs baseline anomaly rules |
| Anomaly Results | `/api/v1/anomalies/` | Stores Contract 5.2 ML anomaly outputs |
| Agent Executions | `/api/v1/agent-executions/` | Stores Contract 5.3 LangGraph state & trace |
| Human Approvals | `/api/v1/human-approvals/` | `POST .../{id}/approve/`, `POST .../{id}/reject/` |
| Settlement Tranches | `/api/v1/settlement-tranches/` | Auto-creates `PENDING` `HumanApproval` on creation |
| Blockchain Receipts | `/api/v1/zk-receipts/` | Stores Contract 5.4 verified on-chain receipts |

## 3. Validated Shared Contracts (Sections 5.1 – 5.4)

### 3.1 Inspection Event (`POST /api/v1/inspections/`) — Student 2 (gRPC/Simulator)
```json
{
  "event_id": "INS-0001",
  "project_id": 12,
  "milestone_id": 3,
  "municipality_id": 5,
  "timestamp": "2026-12-02T10:30:00Z",
  "reported_progress_pct": 42.0,
  "expected_progress_pct": 65.0,
  "disbursed_amount": 18000.0,
  "completed_work_value": 11500.0,
  "latitude": 35.167,
  "longitude": 8.836,
  "location_is_simulated": true,
  "evidence_reference": "inspection/photo-0001.jpg"
}
```

### 3.2 ML Anomaly Result (`POST /api/v1/anomalies/`) — Student 2 (IsolationForest)
```json
{
  "event_id": "INS-0001",
  "is_anomaly": true,
  "anomaly_score": 0.91,
  "severity": "HIGH",
  "reasons": [
    "progress_gap_exceeds_threshold",
    "disbursed_amount_exceeds_completed_work_value"
  ],
  "model_version": "baladiya-anomaly-v1"
}
```

### 3.3 Agent Result (`POST / PATCH /api/v1/agent-executions/`) — Student 3 (LangGraph + FastMCP)
```json
{
  "thread_id": "baladiya-demo-001",
  "proposal_id": 21,
  "status": "AWAITING_HUMAN_APPROVAL",
  "current_step": "policy_gate",
  "cost_estimate_id": 7,
  "funding_allocation_id": 4,
  "anomaly_event_id": null,
  "approval_required": true,
  "explanation": "The proposed allocation requires municipal approval."
}
```
Allowed `status` values: `RUNNING`, `AWAITING_HUMAN_APPROVAL`, `APPROVED`, `REJECTED`, `COMPLETED`, `FAILED`.

### 3.4 Blockchain Receipt (`POST /api/v1/zk-receipts/`) — Student 4 (Solidity + Web3.py)
```json
{
  "commitment_hash": "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "transaction_hash": "0xbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "chain_id": 31337,
  "contract_address": "0x5FbDB2315678afecb367f032d93F642f64180aa3",
  "block_number": 123,
  "status": "CONFIRMED",
  "project_reference": "PROJECT-00012"
}
```

## 4. Quick Integration Notes for Teammates
- **Student 2 (gRPC/ML):** Import models directly from `tunisovereign_core.models` after calling `django.setup()` (with `DJANGO_SETTINGS_MODULE="tunisovereign_project.settings"`), or push via `POST /api/v1/inspections/` and `POST /api/v1/anomalies/` using an `AGENT_SERVICE` JWT token.
- **Student 3 (LangGraph/MCP):** Use `tunisovereign_core.services.recalculate_cost_estimate`, `calculate_quadratic_funding_allocations`, and `process_human_approval` as deterministic backends for `BaladiyaTreasuryMCP` tools.
- **Student 4 (Blockchain):** Only anchor `SettlementTranche` records whose status is `APPROVED` (after `HumanApproval` is `APPROVED`). Never send citizen names, emails, or raw addresses to `TuniSovereignLedger.sol`.
- **Student 5 (GraphQL/Dashboard/n8n):** Replace the Track 1 resolvers in `backend/tunisovereign_core/schema_graphql.py` with ORM queries + `DataLoader` over `Municipality`, `MunicipalBudget`, `PublicWorkProposal`, `PublicWorkProject`, `InspectionEvent`, `AnomalyAndForecastEvent`, and `OnChainZKReceipt`.
