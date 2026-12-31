# Baladiya-Trust — Participatory Municipal Budgeting & Public-Works Oversight Platform

Baladiya-Trust is a multi-protocol civic-governance platform built on Django 6 for Tunisian municipalities. Citizens submit public-works proposals in Tunisian Darja, French, or Arabic; the platform clusters similar proposals, computes deterministic cost estimates and Quadratic Funding allocations, ingests field inspection events over gRPC, detects execution anomalies with IsolationForest + Rolling Z-Score, runs a stateful LangGraph agent connected to a FastMCP server behind a mandatory human-approval gate, anchors salted SHA-256 settlement commitments on a Solidity contract (Foundry Anvil), triggers n8n boundary alerts, and renders live updates in a Streamlit command center.

## Architecture

1. **Django 6 Core & REST/JWT API (`backend/`)** — Normalized domain models, 4-role `StakeholderUser` RBAC (`COOP_MEMBER`, `REGIONAL_AUDITOR`, `NATIONAL_ADMIN`, `AGENT_SERVICE`), SimpleJWT auth, deterministic budgeting/Quadratic Funding rules, PII isolation (e.g., hiding `submitted_by` in public proposal responses), and REST endpoints under `/api/v1/`.
2. **Strawberry GraphQL & Real-Time Channels (`backend/tunisovereign_core/`)** — Authenticated `/graphql/` endpoint with DataLoaders and pagination, plus Redis-backed Django Channels WebSockets (`/ws/events/<municipality_id>/`).
3. **gRPC Service, Simulator & ML Anomaly Engine (`protos/`, `grpc_service/`, `simulator/`, `backend/tunisovereign_core/ml_anomaly.py`)** — Contract-first `proto3` `PublicWorksInspectionService` (Unary + Client-Streaming RPCs on port `50051`), deterministic Tunisian municipal inspection simulator (all coordinates flagged `location_is_simulated=true`), and hybrid `IsolationForest` + Rolling Z-Score + auditable deterministic rules.
4. **LangGraph Agent, FastMCP Server & Skills (`agent/baladiya/`, `mcp_server/`)** — Typed stateful workflow with PostgreSQL checkpointing (`PostgresSaver`) and human-approval interrupts (`AWAITING_HUMAN_APPROVAL`), Groq inference with explicit mock mode, `FastMCP` server (`baladiya_treasury_mcp.py`), and 3 modular skills (`DarjaProposalClustererSkill`, `QuadraticFundingMathSkill`, `ZKSoulboundResidencyVoterSkill`).
5. **Blockchain Settlement Layer (`contracts/`, `web3_service/`)** — Solidity `^0.8.20` contract `TuniSovereignLedger.sol` tested with Foundry and deployed on local Foundry Anvil (`chain_id: 31337`) via `web3_service`.
6. **Dashboard & Boundary Automation (`dashboard/`, `workflows/`, `docker-compose.yml`)** — Streamlit + Plotly + Folium command center with WebSocket refresh and fallback polling, plus self-hosted n8n webhook workflow (`workflows/baladiya_anomaly_alert.json`) for `HIGH`/`CRITICAL` anomaly alerts.

> **Privacy & Cryptography Note:** The delivered blockchain layer stores **salted SHA-256 commitments** (`commitment_hash`) bound to approved settlement references with zero personal data on-chain. It does **not** implement a zero-knowledge circuit or ZK proof verifier. See `docs/BLOCKCHAIN.md` and `docs/BLOCKCHAIN_PRIVACY.md` for details.

## Repository Structure

```text
baladiya-trust-civic-ai/
|-- backend/
|   |-- manage.py
|   |-- tunisovereign_project/
|   |   |-- asgi.py                        # HTTP + Django Channels WebSocket router
|   |   |-- settings.py                    # PostgreSQL 16, Redis Channels, SimpleJWT
|   |   |-- urls.py                        # /admin/, /api/, /graphql/
|   |   `-- wsgi.py
|   `-- tunisovereign_core/
|       |-- admin.py
|       |-- api_rest.py                    # DRF ViewSets, JWT endpoints, inspection ingest
|       |-- apps.py
|       |-- consumers.py                   # Authenticated WebSocket consumers
|       |-- exceptions.py
|       |-- migrations/0001_initial.py
|       |-- ml_anomaly.py                  # IsolationForest + Rolling Z-Score & evaluation
|       |-- models.py                      # Domain ORM models & StakeholderUser
|       |-- n8n_notifications.py           # Outbound anomaly webhook notifications
|       |-- permissions.py                 # 4-role RBAC permissions
|       |-- realtime.py                    # Channel event publishers
|       |-- routing.py                     # WebSocket URL patterns
|       |-- schema_graphql.py              # Strawberry GraphQL schema + DataLoaders
|       |-- serializers.py                 # DRF serializers & PII filtering
|       |-- services.py                    # Cost estimation, Quadratic Funding & domain rules
|       |-- tests.py                       # Django REST/JWT/RBAC/business-logic tests
|       `-- urls.py
|-- protos/
|   `-- tunisovereign.proto                # proto3 contract (PublicWorksInspectionService)
|-- grpc_service/
|   |-- server.py                          # gRPC server (port 50051)
|   |-- client.py                          # Unary & streaming demo client
|   |-- tunisovereign_pb2.py               # Generated protobuf stubs
|   `-- tunisovereign_pb2_grpc.py
|-- simulator/
|   |-- tunisian_simulator.py              # Reproducible public-works inspection generator
|   `-- data/                              # Generated CSV, JSON & saved joblib model
|-- agent/baladiya/
|   |-- SKILL.md                           # Agent context harness
|   |-- api.py, cli.py, config.py, contracts.py, data_source.py, dependencies.py
|   |-- graph.py, nodes.py, state.py       # Stateful LangGraph workflow & checkpointer
|   |-- llm.py                             # Groq integration with explicit mock mode
|   |-- services.py, settlement.py
|   `-- skills/
|       |-- base.py
|       |-- darja_proposal_clusterer.py
|       |-- quadratic_funding.py
|       `-- zk_soulbound_residency_voter.py
|-- mcp_server/
|   `-- baladiya_treasury_mcp.py           # FastMCP server (resources, prompts, tools)
|-- contracts/
|   |-- TuniSovereignLedger.sol            # Solidity ^0.8.20 settlement anchor contract
|   |-- abi/TuniSovereignLedger.json
|   |-- deployments/                       # chain-31337.json & latest.json
|   |-- script/Deploy.s.sol
|   |-- test/TuniSovereignLedger.t.sol     # Foundry unit test suite (21 tests)
|   `-- web3_zk_client.py                  # Legacy commitment helper shim
|-- web3_service/                          # Web3.py client, bridge, CLI, deployment & commitments
|-- scripts/
|   `-- collect_blockchain_evidence.py
|-- dashboard/
|   `-- streamlit_command_center.py        # Streamlit + Plotly + Folium + WebSocket UI
|-- workflows/
|   |-- baladiya_anomaly_alert.json        # Active n8n anomaly alert workflow
|   `-- tunisovereign_n8n_boundary_workflow.json # Legacy starter template workflow
|-- tests/                                 # Pytest suite (gRPC/ML, agent, MCP, skills, Web3, PG)
|-- docs/                                  # Architecture, contracts, UML, guides & evidence
|-- AGENTS.md
|-- Dockerfile
|-- docker-compose.yml                     # Unified 7-service stack
|-- foundry.toml
|-- pytest.ini
|-- requirements.txt
|-- requirements-agent.txt
`-- .env.example
```

## Quickstart with Docker Compose

> Commands below use PowerShell (Windows) syntax; on Linux/macOS adapt them to your shell (`cp` instead of `Copy-Item`, `export VAR=value` instead of `$env:VAR="value"`).

From the repository root, with Docker Desktop running:

1. Create your local `.env` from `.env.example` (never commit `.env` or secrets):
   ```powershell
   Copy-Item .env.example .env
   ```
   For production-grade JWT signing (and to silence `InsecureKeyLengthWarning`), set `DJANGO_SECRET_KEY` to at least 32 characters.

2. Validate, build, and start all 7 services (`db`, `redis`, `anvil-blockchain`, `backend`, `grpc-server`, `dashboard`, `n8n-boundary`):
   ```powershell
   docker compose config --quiet
   docker compose up --build -d
   docker compose ps
   ```
   When images are already built, start with `docker compose up -d`.

3. Create an admin account on a fresh database (optional, for exploring the dashboard):
   ```powershell
   docker compose exec backend python backend/manage.py createsuperuser --username admin
   ```

4. Stop containers without deleting database or n8n data (avoid `-v` if you want to keep demo data):
   ```powershell
   docker compose down
   ```

### Exposed Local Endpoints

- **Streamlit Command Center:** `http://127.0.0.1:8501`
- **Django REST API:** `http://127.0.0.1:8000` (`POST /api/auth/login/`, `GET /api/auth/me/`, `/api/v1/...`)
- **Strawberry GraphQL:** `http://127.0.0.1:8000/graphql/` (`Authorization: Bearer <access_token>`)
- **WebSocket Events:** `ws://127.0.0.1:8000/ws/events/<municipality_id>/`
- **gRPC Service:** `127.0.0.1:50051`
- **Foundry Anvil RPC:** `http://127.0.0.1:8545` (`chain_id: 31337`)
- **n8n Editor & Webhook:** `http://127.0.0.1:5678` (`POST /webhook/baladiya-anomaly`)

## Environment Variables & n8n Setup

Key variables configured via `.env` / `docker-compose.yml`:

- `CHANNEL_REDIS_URL` — `redis://127.0.0.1:6379/0` locally, `redis://redis:6379/0` in Compose.
- `DASHBOARD_API_URL`, `DASHBOARD_WS_URL`, `DASHBOARD_WS_ORIGIN` — Backend HTTP/WebSocket addresses used by Streamlit.
- `N8N_ALERT_URL` — `http://127.0.0.1:5678/webhook/baladiya-anomaly` locally, `http://n8n-boundary:5678/webhook/baladiya-anomaly` in Compose.
- `N8N_ALERT_TOKEN` — Shared secret sent as `X-Baladiya-Token` header for authenticated outbound Django alerts.

On a fresh n8n volume, open `http://127.0.0.1:5678`, import `workflows/baladiya_anomaly_alert.json`, configure the webhook authentication (`Header Auth` with `X-Baladiya-Token` matching `N8N_ALERT_TOKEN`, or `None` for local manual testing), and publish the workflow.

### Real-Time WebSocket Events

Payload shape: `{"event": "project.progress.updated", "municipality_id": 1, "timestamp": "<ISO-8601>"}`.
Published by Django signals: `proposal.created`, `project.progress.updated`, `inspection.received`, `anomaly.detected`, `agent.status.updated`. The `settlement.confirmed` event is part of the shared contract and remains pending wiring after on-chain confirmation.

## Local Development & Verification

### 1. Django Unit Tests & ML Evaluation

```powershell
$env:USE_SQLITE_FOR_TESTS="True"
python backend/manage.py test tunisovereign_core.tests -v 2
$env:USE_SQLITE_FOR_TESTS="False"

python backend/tunisovereign_core/ml_anomaly.py
```

Latest verified ML metrics (`baladiya-anomaly-v1`, 480 train / 480 eval samples, 72 injected anomalies):
- **Precision:** `0.6316` | **Recall:** `1.0` | **F1-Score:** `0.7742`
- **Confusion Matrix:** `TP=72`, `FP=42`, `TN=366`, `FN=0`

### 2. Pytest Suite (gRPC/ML, LangGraph, FastMCP, Skills, Web3 Service)

Use `python -m pytest` (recommended on Windows if the virtual environment folder was moved):

```powershell
python -m pytest -v
```

### 3. Live PostgreSQL Checkpointing & Foundry Anvil Tests

With `db` and `anvil-blockchain` running (`docker compose up -d db anvil-blockchain`):

```powershell
# PostgreSQL migrations & LangGraph checkpoint persistence
python backend/manage.py migrate
$env:BALADIYA_TEST_DATABASE_URL="postgresql://postgres:postgres@localhost:5432/tunisovereign_db"
python -m pytest tests/test_checkpoint_postgres.py -v
Remove-Item Env:BALADIYA_TEST_DATABASE_URL

# Foundry build & Solidity unit tests (21/21 passing)
docker run --rm --entrypoint forge -v "${PWD}:/workspace" -w /workspace ghcr.io/foundry-rs/foundry:latest build
docker run --rm --entrypoint forge -v "${PWD}:/workspace" -w /workspace ghcr.io/foundry-rs/foundry:latest test -vvv

# Deploy to local Anvil & run live Web3 round-trip tests (2/2 passing)
$env:WEB3_RPC_URL="http://127.0.0.1:8545"
$env:WEB3_CHAIN_ID="31337"
# Use the Anvil default account #0 private key printed by `anvil` on startup (local test account only, never a real key)
$env:WEB3_PRIVATE_KEY="<anvil-default-account-0-key>"
$deployJson = python -m web3_service.cli deploy
$env:WEB3_CONTRACT_ADDRESS = ($deployJson | ConvertFrom-Json).contract_address
$env:BALADIYA_LIVE_BLOCKCHAIN="1"
python -m pytest tests/test_blockchain_live.py -v
Remove-Item Env:BALADIYA_LIVE_BLOCKCHAIN, Env:WEB3_PRIVATE_KEY, Env:WEB3_CONTRACT_ADDRESS, Env:WEB3_RPC_URL, Env:WEB3_CHAIN_ID -ErrorAction SilentlyContinue
```

### 4. gRPC Client & Stub Regeneration

```powershell
# Test running gRPC server container
python grpc_service/client.py --target 127.0.0.1:50051

# Regenerate stubs if protos/tunisovereign.proto changes
python -m grpc_tools.protoc -I./protos --python_out=./grpc_service --grpc_python_out=./grpc_service ./protos/tunisovereign.proto

# Run deterministic simulator
python simulator/tunisian_simulator.py --seed 42 --projects 12 --milestones 4 --steps 10
```

## Verified Status Summary

- **Django tests (`tunisovereign_core.tests`):** `6/6 OK`
- **Pytest (unit + live PG + live Anvil):** `101/101 passed` (`98` non-live + `1` PostgreSQL checkpoint + `2` Anvil round-trip/error tests)
- **Foundry Solidity (`TuniSovereignLedger.t.sol`):** `21/21 passed`
- **Live gRPC container (`127.0.0.1:50051`):** Unary (`INS-0001` flagged `HIGH`, `0.85`) and Streaming (`24` events / `8` anomalies) verified
- **Docker Compose stack & E2E verification:** All 7 containers up, Redis `PONG`, Anvil `0x7a69` (`31337`), REST JWT/RBAC/PII isolation, anomaly auto-pause, `HumanApproval`, Anvil receipt persistence, GraphQL auth (`403` unauthenticated / `200` authenticated), n8n webhook execution (`Succeeded`), and Streamlit dashboard login verified.

## Known Limitations

- The legacy file `workflows/tunisovereign_n8n_boundary_workflow.json` remains in the repository for reference; use `workflows/baladiya_anomaly_alert.json` for Track 4.
- `n8n` anomaly notifications are best-effort (no durable retry queue) and require importing/publishing the workflow on a fresh volume.
- `settlement.confirmed` WebSocket emission is not yet wired to blockchain confirmation events.
- Geographic coordinates in simulated data are synthetic approximations flagged with `location_is_simulated=true`.
- PostgreSQL and Redis ports are exposed to localhost for local development; restrict them before any non-local deployment.

## Detailed Documentation

- `docs/UML_CLASS_DIAGRAM.md` — Domain UML class diagram and privacy notes
- `docs/API_AND_INTEGRATION_GUIDE.md` — REST API endpoints and cross-layer contracts
- `docs/INTEGRATION_CONTRACTS.md` — Shared status codes and JSON payloads
- `docs/GRPC_AND_ML_GUIDE.md` — gRPC contract, simulator scenarios, and ML thresholds
- `docs/AGENT_CONTRACT.md`, `docs/WORKFLOW.md`, `docs/CHECKPOINTING.md`, `docs/MCP_SERVER.md`, `docs/SKILLS.md`, `docs/FINAL_REPORT.md` — LangGraph, FastMCP, and Skills documentation
- `docs/BLOCKCHAIN.md`, `docs/BLOCKCHAIN_PRIVACY.md`, `docs/BLOCKCHAIN_INTEGRATION.md`, `docs/BLOCKCHAIN_FINAL_REPORT.md` — Smart contract, privacy model, and Anvil evidence (`docs/evidence/anvil-settlement.json`)

## License

See `LICENSE` in the repository root.