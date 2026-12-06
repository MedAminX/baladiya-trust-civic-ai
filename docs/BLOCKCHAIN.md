# Blockchain Settlement Layer (Student 4)

This document describes the Solidity contract, Foundry test suite and Web3.py
settlement service delivered for **Baladiya-Trust (Track 4)**.

> **Honesty note.** The on-chain value is a **salted SHA-256 commitment** used as
> a tamper-evident integrity anchor. It is **not a zero-knowledge proof**. No
> ZK circuit, witness generator or verifier is used anywhere in this
> workstream. See [BLOCKCHAIN_PRIVACY.md](BLOCKCHAIN_PRIVACY.md).

## 1. What was delivered

| Area | Files |
| :--- | :--- |
| Contract | `contracts/TuniSovereignLedger.sol` |
| ABI | `contracts/abi/TuniSovereignLedger.json` |
| Foundry config | `foundry.toml` |
| Solidity tests (21) | `contracts/test/TuniSovereignLedger.t.sol` |
| Deploy script | `contracts/script/Deploy.s.sol` |
| Python package | `web3_service/` (`commitments`, `models`, `client`, `service`, `deploy`, `bridge`, `cli`, `artifacts`) |
| Python tests (35 unit + 2 live) | `tests/test_blockchain_service.py`, `tests/test_blockchain_live.py` |
| HTTP bridge | `python -m web3_service.bridge` |
| CLI | `python -m web3_service.cli` |
| Evidence collector | `scripts/collect_blockchain_evidence.py` |
| Real Anvil evidence | `docs/evidence/anvil-settlement.json`, `contracts/deployments/latest.json` |
| Environment template | `.env.example` |

## 2. Contract design

`TuniSovereignLedger` stores one record per approved settlement tranche:

```solidity
struct Settlement {
    bytes32 commitmentHash;       // salted SHA-256 commitment (off-chain witness)
    bytes32 settlementReference;  // unique tranche reference
    bytes32 approvalReference;    // human approval (or policy-exemption) reference
    string  projectReference;     // public project code, max 64 chars
    uint256 amountMillimes;       // integer millimes, 1 TND = 1000
    uint256 recordedAt;           // block timestamp
    address recordedBy;           // authorized settler address
}
```

### Invariants enforced on-chain

1. **Authorization** - only the owner and addresses explicitly authorized via
   `setSettler(address, bool)` may call `recordSettlement`. The owner is the
   deployer. Ownership transfer revokes the previous owner's settler rights.
2. **Duplicate prevention** - a commitment hash and a settlement reference can
   each be anchored exactly once (`DuplicateCommitment`,
   `DuplicateSettlement`). Different tranches of the same project are allowed.
3. **Reference validation** - commitment, settlement reference and approval
   reference must be non-zero `bytes32` values.
4. **Amount validation** - `amountMillimes` must be strictly positive.
5. **Project reference validation** - non-empty and at most 64 bytes. Only a
   public project code belongs here; personal data is rejected by the Python
   validator before signing and must never be sent.
6. **Events** - `SettlementRecorded` emits the commitment, both references, the
   project code, amount, executor address and timestamp. `SettlerUpdated` and
   `OwnershipTransferred` make access-control changes auditable.
7. **Read/verification methods** - `getSettlement`, `isSettled`,
   `settlementKeyAt`, `settlementCount`, `isSettler`, `owner`.

Custom errors are used instead of revert strings: `Unauthorized`,
`InvalidAddress`, `InvalidCommitment`, `InvalidSettlementReference`,
`InvalidApprovalReference`, `InvalidProjectReference`, `InvalidAmount`,
`DuplicateCommitment`, `DuplicateSettlement`, `SettlementNotFound`.

### What the contract does **not** do

- It does not move funds. Settlement execution remains an off-chain treasury
  process; the chain only anchors the approved reference.
- It cannot verify that a human actually approved the payment. The trusted
  backend/agent submits only requests whose `HumanApproval` is `APPROVED`; the
  contract requires a non-zero approval reference and the service requires a
  positive approval id when `approval_required=True`.
- It does not verify a zero-knowledge proof (there is none).

## 3. Build and test with Foundry (Docker)

Foundry is not required on the host. The verified commands use the official
image (`forge 1.9.0`, `solc 0.8.20` downloaded by Foundry):

```powershell
docker run --rm -v "${PWD}:/work" -w /work --entrypoint forge `
  ghcr.io/foundry-rs/foundry:latest build

docker run --rm -v "${PWD}:/work" -w /work --entrypoint forge `
  ghcr.io/foundry-rs/foundry:latest test -vv
```

Expected result: **21 tests passed**.

## 4. Local Anvil deployment and settlement

```powershell
# 1. Start Anvil (chain id 31337)
docker run -d --rm --name baladiya-anvil -p 8545:8545 `
  --entrypoint anvil ghcr.io/foundry-rs/foundry:latest `
  --host 0.0.0.0 --chain-id 31337

# 2. Point the service at a LOCAL Anvil key only
$env:WEB3_RPC_URL = "http://127.0.0.1:8545"
$env:WEB3_PRIVATE_KEY = "<anvil-account-0-private-key>"

# 3. Deploy (writes verified deployment evidence)
python -m web3_service.cli deploy --wait

# 4. Export the address printed by the previous command
$env:WEB3_CONTRACT_ADDRESS = "0x..."

# 5. Submit one approved settlement
python -m web3_service.cli settle `
  --id 1001 --thread-id "baladiya-demo-001" --proposal-id 21 `
  --approval-id 5 --amount-tnd 1220.025 --project-reference "PROJECT-00021"

# 6. Read it back from the chain
python -m web3_service.cli get <commitment_hash>

# 7. Collect public evidence (no private key in the output)
$env:WEB3_TX_HASH = "<transaction hash>"
python scripts/collect_blockchain_evidence.py
```

`deploy` waits for the receipt, checks `status == 1`, confirms runtime bytecode
is present, exports the ABI and writes `contracts/deployments/latest.json` plus
`contracts/deployments/chain-<id>.json`.

`settle` returns `CONFIRMED` only after:
1. the transaction is signed and broadcast;
2. a receipt is received before `WEB3_RECEIPT_TIMEOUT_S`;
3. `receipt.status == 1`;
4. the matching `SettlementRecorded` event is decoded from the receipt logs.

A timeout, RPC error, revert, missing event or malformed receipt produces
`FAILED` with a non-empty `error` and no transaction hash claim.

## 5. HTTP bridge for Student 3

Student 3's `HttpSettlementAdapter` posts a `SettlementRequest` JSON object.
Run the standard-library bridge:

```powershell
$env:WEB3_RPC_URL = "http://127.0.0.1:8545"
$env:WEB3_CONTRACT_ADDRESS = "0x..."
$env:WEB3_PRIVATE_KEY = "<local anvil key>"
python -m web3_service.bridge --host 127.0.0.1 --port 8090
```

Then in the agent environment:

```dotenv
BALADIYA_SETTLEMENT_MODE=http
BALADIYA_SETTLEMENT_URL=http://127.0.0.1:8090/settle
```

Endpoints:

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `GET` | `/health` | RPC, chain id, contract code presence, signer address |
| `GET` | `/deployment` | Latest deployment evidence |
| `GET` | `/settlements/<commitment>` | Read an anchored settlement |
| `POST` | `/settle` | Validate and submit a settlement |

`POST /settle` returns the full receipt plus the exact fields expected by
Student 3 (`settlement_request_id`, `tx_hash`, `status`, `block_number`,
`chain_id`, `contract_address`, `provenance`, `mocked`, `confirmed_at`,
`error`). Set `BALADIYA_SETTLEMENT_TOKEN` to require
`Authorization: Bearer <token>`.

## 6. Real evidence captured on Anvil

These values were produced by the commands above on **2026-12-06** and are
reproduced in `docs/evidence/anvil-settlement.json`.

| Field | Value |
| :--- | :--- |
| Network | Foundry Anvil (local), chain id `31337` |
| Contract | `TuniSovereignLedger` |
| Contract address | `0x5FbDB2315678afecb367f032d93F642f64180aa3` |
| Deployment tx | `0x4f0dda21e394ad6856e6d25b383c44e8fc2870bb60278b33cd6482f14aefd7d0` |
| Deployment block | `1` (status `1`, gas `780850`) |
| Settlement tx | `0x5f751178d2494bce38c9fc5ece6f76d388f696abee29091bda40ac204a8e3d98` |
| Settlement block | `2` (status `1`, gas `296915`, 1 log) |
| Commitment | `0x833d2ce7c04f19efe7cbfcca7a6490c5fe990534ac2584c551a6adcbb8719112` |
| Settlement reference | `0x8be41fadee95802789b559d9cd257811af75d79151757bed23b4dcc77b4bf063` |
| Approval reference | `0xe65eff27e3a8f81412177ceb2d7c934b7948df3e315271bcf4043bd3583083c6` |
| Project / amount | `PROJECT-00021` / `1220025` millimes (1220.025 TND) |
| Event | `SettlementRecorded` at block 2, log index 0 |
| Recorded by | `0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266` |

Additional observed behaviour:

- Re-submitting the same request returned `FAILED` with
  `"already anchored on-chain"` and **no** new transaction.
- Submitting from a key that is not an authorized settler returned `FAILED`
  with `Unauthorized() [0x82b42900]` and no transaction hash.
- The live test `tests/test_blockchain_live.py::test_anvil_settlement_round_trip`
  passed against the running Anvil node.

> Anvil is ephemeral. After a restart these exact addresses/hashes will not
> exist; re-run the deployment and evidence commands to produce fresh values.
> The committed JSON is a record of a real run, not a fixture used at runtime.

## 7. Python tests

```powershell
# 35 unit tests, no chain required
python -m pytest tests/test_blockchain_service.py -q

# 2 live tests, requires a running Anvil + deployment
$env:BALADIYA_LIVE_BLOCKCHAIN = "1"
$env:WEB3_RPC_URL = "http://127.0.0.1:8545"
$env:WEB3_CONTRACT_ADDRESS = "0x5FbDB2315678afecb367f032d93F642f64180aa3"
$env:WEB3_PRIVATE_KEY = "<local anvil key>"
python -m pytest tests/test_blockchain_live.py -q
```

Covered: amount conversion/validation, bytes32/reference validation, project
reference privacy checks, deterministic and salt-sensitive commitments,
Student 3 payload parsing, approval gate, malformed requests, duplicate
prevention, receipt verification, adapter timeouts/exceptions,
agent/dashboard receipt projections, HTTP bridge health/auth/error paths, and a
live Anvil settlement round trip with event and on-chain read verification.
