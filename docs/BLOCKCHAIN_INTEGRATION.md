# Cross-Team Integration Guide (Students 1, 3 and 5)

The blockchain workstream is deliberately isolated:

```text
Student 3 agent (LangGraph / FastMCP)
        │  SettlementRequest JSON (HTTP)
        ▼
web3_service.bridge  ──►  SettlementService  ──►  LedgerClient  ──►  Anvil
        │                                              │
        │  structured receipt                          └─ receipt + event verification
        ▼
Student 1 Django (OnChainZKReceipt) / Student 5 dashboard
```

No Django, ML, agent or dashboard module was rewritten. The integration surface
is the HTTP bridge, the Python package and the ABI.

## 1. Environment

```dotenv
# Shared
WEB3_RPC_URL=http://localhost:8545
WEB3_CHAIN_ID=31337
WEB3_CONTRACT_ADDRESS=0x5FbDB2315678afecb367f032d93F642f64180aa3
WEB3_RECEIPT_TIMEOUT_S=60

# Local Anvil test key only; never a funded key
WEB3_PRIVATE_KEY=...
# Alias accepted for compatibility with the starter:
# AGENT_PRIVATE_KEY=...
# CONTRACT_ADDRESS=...

# Student 3
BALADIYA_SETTLEMENT_MODE=http
BALADIYA_SETTLEMENT_URL=http://127.0.0.1:8090/settle
BALADIYA_SETTLEMENT_TIMEOUT_S=60

# Bridge
BALADIYA_SETTLEMENT_HOST=127.0.0.1
BALADIYA_SETTLEMENT_PORT=8090
BALADIYA_SETTLEMENT_TOKEN=
```

`WEB3_CONTRACT_ADDRESS` and `WEB3_PRIVATE_KEY` take precedence; the starter
aliases `CONTRACT_ADDRESS` and `AGENT_PRIVATE_KEY` are read as fallbacks.

## 2. Student 3 → Student 4 (agent to settlement)

### 2.1 What the agent sends

Student 3 already has `SettlementRequest` in
`agent/baladiya/contracts.py`. The bridge accepts that JSON as-is:

```json
{
  "id": 1001,
  "thread_id": "baladiya-demo-001",
  "proposal_id": 21,
  "approval_id": 5,
  "cost_estimate_id": 4,
  "funding_allocation_id": 2,
  "amount_tnd": 1220.025,
  "currency": "TND",
  "recipient_ref": "municipality-treasury-5",
  "status": "PREPARED",
  "commitment": "0x833d2ce7c04f19efe7cbfcca7a6490c5fe990534ac2584c551a6adcbb8719112",
  "created_at": "2026-12-06T14:58:54+00:00"
}
```

Optional richer fields: `approval_required`, `approval_code`,
`settlement_reference`, `approval_reference`, `amount_millimes`,
`project_reference`.

### 2.2 Approval semantics

| Request | Result |
| :--- | :--- |
| `approval_id > 0` | Normal approved settlement; approval reference = hash of id/code |
| `approval_id = 0` explicitly | Policy exemption; approval reference binds to the settlement reference |
| `approval_id` absent | **Rejected** - an incomplete request cannot bypass the gate by omission |
| `approval_required=true` + `approval_id=0` | **Rejected** |
| `approval_required=false` | Policy exemption, still anchored with a unique reference |

The service cannot inspect the Django `HumanApproval` row. Student 3 must call
the bridge only after its policy/approval workflow has produced an approved or
explicitly exempt settlement. This is the human approval gate.

### 2.3 Response

The bridge returns HTTP 200 for every syntactically valid settlement request,
including `FAILED`/`BLOCKED`, so Student 3 receives the structured receipt
instead of a generic transport error. Malformed JSON/schema and missing
authorization are rejected with HTTP 400/401. The body contains the full
receipt:

```json
{
  "settlement_request_id": 1001,
  "tx_hash": "0x5f751178d2494bce38c9fc5ece6f76d388f696abee29091bda40ac204a8e3d98",
  "status": "CONFIRMED",
  "block_number": 2,
  "chain_id": 31337,
  "contract_address": "0x5FbDB2315678afecb367f032d93F642f64180aa3",
  "provenance": "blockchain",
  "mocked": false,
  "confirmed_at": "2026-12-06T14:58:54+00:00",
  "error": "",
  "commitment_hash": "0x833d...9112",
  "settlement_reference": "0x8be4...f063",
  "approval_reference": "0xe65e...83c6",
  "project_reference": "PROJECT-00021",
  "amount_millimes": 1220025,
  "proof_type": "salted-sha256-commitment",
  "is_zero_knowledge": false
}
```

Student 3's `HttpSettlementAdapter` already validates `tx_hash` and the
`CONFIRMED`/`FAILED`/`PENDING` status. A non-2xx response is mapped to `FAILED`
with the transport error text.

`BLOCKED` is local validation (bad schema, missing approval, contract not
configured). It is never a chain transaction and is projected to `FAILED` for
Student 3's stricter schema.

### 2.4 Starting the bridge

```powershell
python -m web3_service.bridge --host 127.0.0.1 --port 8090
```

Or in-process from Django/agent code:

```python
from web3_service import SettlementService, LedgerClient

service = SettlementService(LedgerClient())
receipt = service.settle(request.model_dump(mode="json"))
```

## 3. Student 1 → Student 4 (Django persistence)

`SettlementReceipt.to_django_receipt()` maps to the existing
`OnChainZKReceipt` model:

| Receipt | Django `OnChainZKReceipt` |
| :--- | :--- |
| `commitment_hash` | `commitment_hash` |
| `transaction_hash` | `transaction_hash` |
| `chain_id` | `chain_id` |
| `contract_address` | `contract_address` |
| `block_number` | `block_number` |
| `status` | `status` |
| `project_reference` | `project_reference` |
| `amount_millimes`, references, `proof_type`, `is_zero_knowledge` | `public_inputs_json` |
| fixed `"Foundry-Anvil-Local"` | `network_name` |

Recommended persistence rule: store a receipt row **only** for
`CONFIRMED`/`PENDING`, and store the `error` text for `FAILED`/`BLOCKED` in the
settlement request audit trail. Never mark a tranche `CONFIRMED` without a
non-empty `transaction_hash` and a positive `block_number`.

The model name `OnChainZKReceipt` is inherited from the starter. It does not
mean the record contains a ZK proof; the service explicitly writes
`proof_type = "salted-sha256-commitment"` and `is_zero_knowledge = false`.

## 4. Student 5 → Student 4 (dashboard)

Useful read-only endpoints:

- `GET /health` - RPC reachable, chain id, contract code present, signer address.
- `GET /deployment` - contract address, deployment tx, block, chain id.
- `GET /settlements/<commitment_hash>` - anchored record.

Dashboard status mapping:

| Receipt status | UI meaning |
| :--- | :--- |
| `CONFIRMED` | Anchored and verified; show tx hash, block, chain id and address |
| `PENDING` | Submitted or in flight; show a spinner, never a checkmark |
| `FAILED` | Not anchored; show the error, no fake tx hash |
| `BLOCKED` | Rejected locally before signing; show the validation error |

Always label local Anvil data as **local testnet**, not as production or
zero-knowledge.

## 5. Deploying and authorizing a separate settler

The deployer is the owner and initial settler. For a separate backend signer:

```bash
# With Foundry cast (owner key)
cast send $WEB3_CONTRACT_ADDRESS \
  "setSettler(address,bool)" $SETTLER_ADDRESS true \
  --rpc-url http://127.0.0.1:8545 --private-key $OWNER_PRIVATE_KEY
```

Or with Web3.py:

```python
from web3 import Web3
from web3_service import load_abi

w3 = Web3(Web3.HTTPProvider("http://127.0.0.1:8545"))
contract = w3.eth.contract(address=address, abi=load_abi())
tx = contract.functions.setSettler(settler, True).build_transaction({...})
```

Revoke a compromised settler with `setSettler(address, false)`.
`transferOwnership` also revokes the previous owner's settler right.

## 6. Failure and timeout contract

The service guarantees the following:

- no transaction hash is returned unless `send_raw_transaction` actually ran;
- `CONFIRMED` requires a receipt with `status == 1`;
- `CONFIRMED` requires the decoded `SettlementRecorded` event in that receipt;
- `CONFIRMED` requires a positive block number and a valid 32-byte tx hash;
- a receipt whose commitment hash does not match the instruction is `FAILED`;
- `WEB3_RECEIPT_TIMEOUT_S` expiry is `FAILED` with the timeout text;
- an unreachable RPC is `FAILED` (or `BLOCKED` if no contract/key is configured);
- a contract revert includes the decoded custom error name when available.

There is no automatic retry in the service. Retrying a settlement with the same
commitment is refused as a duplicate; a genuinely new attempt needs a new
settlement reference (and therefore a new commitment).

## 7. Files owned by this workstream

```text
contracts/TuniSovereignLedger.sol
contracts/abi/TuniSovereignLedger.json
contracts/test/TuniSovereignLedger.t.sol
contracts/script/Deploy.s.sol
contracts/deployments/*.json
contracts/web3_zk_client.py        # compatibility shim, see note below
foundry.toml
web3_service/
scripts/collect_blockchain_evidence.py
tests/test_blockchain_service.py
tests/test_blockchain_live.py
docs/BLOCKCHAIN*.md
docs/evidence/
.env.example (blockchain section)
requirements.txt (web3 dependencies)
```

`contracts/web3_zk_client.py` is the starter's old client. It is kept only so
that any external import fails loudly instead of fabricating a transaction. It
now computes an honest salted SHA-256 commitment, retires the misleading
`anchor_commitment_on_anvil` path, and points callers to `web3_service`. It is
not used by the settlement path.
