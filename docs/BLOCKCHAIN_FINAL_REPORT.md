# Student 4 Final Report - Blockchain, Solidity & Web3.py

**Track:** Baladiya-Trust (Track 4)  
**Workstream:** approved settlement anchoring, Solidity contract, Foundry tests,
Web3.py service, HTTP bridge, privacy analysis and cross-team integration.  
**Branch:** `feature/blockchain`  
**Base:** `integration` at `3a3bad4`  
**Implementation commit:** `d901fdd4029503cafbf6e976e367c3373e2ac4fe`  
**Target PR base:** `integration` (never `main`)  
**Date of evidence run:** 2026-12-06

## 1. Executive summary

The workstream delivers a real, tested settlement anchor on a local Foundry
Anvil chain:

- a rewritten `TuniSovereignLedger.sol` with access control, duplicate
  prevention, reference/amount validation, events and read methods;
- **21 Foundry tests passing**;
- a `web3_service` Python package with commit/reference helpers, typed models,
  an approval-gated service, a receipt-verifying Web3.py client, a deployment
  CLI, an HTTP bridge and a CLI;
- **35 unit tests passing** and **2 live Anvil tests passing**;
- the full repository pytest suite: **98 passed, 3 skipped** (the skips are the
  opt-in live-chain test module and the PostgreSQL checkpoint test);
- a real deployment and a real settlement transaction, with contract address,
  chain id, block numbers, tx hashes and decoded `SettlementRecorded` event
  stored in `docs/evidence/anvil-settlement.json`.

The chain value is a **salted SHA-256 commitment**, not a zero-knowledge proof.
No ZK circuit, witness generator, proving key or verifier exists in this
delivery. Nothing in the code or report claims otherwise.

## 2. Delivered files

| Path | Purpose |
| :--- | :--- |
| `contracts/TuniSovereignLedger.sol` | Secure settlement anchor |
| `contracts/abi/TuniSovereignLedger.json` | Exported ABI (26 entries) |
| `contracts/test/TuniSovereignLedger.t.sol` | 21 self-contained Foundry tests |
| `contracts/script/Deploy.s.sol` | Foundry deployment script |
| `contracts/deployments/latest.json` | Real deployment evidence |
| `contracts/deployments/chain-31337.json` | Same evidence, keyed by chain id |
| `contracts/web3_zk_client.py` | Honest legacy shim; no fabricated tx hash |
| `foundry.toml` | Foundry root config (`contracts` src/test/script) |
| `web3_service/commitments.py` | Salted commitment, references, amounts |
| `web3_service/models.py` | Instruction/receipt models and agent payload parser |
| `web3_service/client.py` | Web3.py adapter with receipt/event verification |
| `web3_service/service.py` | Approval gate, duplicate guard, receipt validation |
| `web3_service/deploy.py` | Deployment, RPC wait, on-chain verification |
| `web3_service/bridge.py` | Standard-library HTTP bridge for Student 3 |
| `web3_service/cli.py` | `deploy`, `settle`, `health`, `get`, `verify`, `export-abi` |
| `web3_service/artifacts.py` | ABI/bytecode/artifact loading and export |
| `scripts/collect_blockchain_evidence.py` | Public chain evidence collector |
| `tests/test_blockchain_service.py` | 35 unit tests (no chain required) |
| `tests/test_blockchain_live.py` | 2 opt-in live Anvil tests |
| `docs/BLOCKCHAIN.md` | Contract, build, deploy and evidence guide |
| `docs/BLOCKCHAIN_PRIVACY.md` | PII policy, hash vs commitment vs ZK, threat model |
| `docs/BLOCKCHAIN_INTEGRATION.md` | Student 1/3/5 integration contract |
| `docs/evidence/anvil-settlement.json` | Real transaction/receipt/event evidence |
| `.env.example` | Blockchain section, no secrets |
| `requirements.txt` | `web3`, `eth-account`, `eth-utils`, `pytest` |

## 3. Contract behaviour

`recordSettlement(commitmentHash, settlementReference, approvalReference,
projectReference, amountMillimes)` is callable only by an authorized settler.

Enforced:

- non-zero commitment, settlement and approval references;
- non-empty project reference of at most 64 bytes;
- strictly positive integer amount in millimes;
- unique commitment hash and unique settlement reference;
- event `SettlementRecorded` with all public fields plus executor and timestamp;
- owner-managed settler allow-list with `SettlerUpdated` events;
- ownership transfer revokes the previous owner's settler right;
- read methods `getSettlement`, `isSettled`, `settlementKeyAt`,
  `settlementCount`, `isSettler`, `owner`;
- custom errors for precise failure diagnosis.

Not enforced on-chain (documented limitation): the contract cannot inspect the
off-chain `HumanApproval` row, cannot move funds, and cannot verify a ZK proof.
The trusted agent/backend must submit only approved or explicitly exempt
settlements. The service rejects `approval_required=true` without a positive
approval id.

## 4. Actual Anvil evidence

Commands used: `python -m web3_service.cli deploy --wait`, then
`python -m web3_service.cli settle ...`, then
`python scripts/collect_blockchain_evidence.py`.

| Field | Actual value |
| :--- | :--- |
| Chain | Foundry Anvil local, chain id `31337` |
| Contract | `TuniSovereignLedger` |
| Contract address | `0x5FbDB2315678afecb367f032d93F642f64180aa3` |
| Deployment tx | `0x4f0dda21e394ad6856e6d25b383c44e8fc2870bb60278b33cd6482f14aefd7d0` |
| Deployment block | `1` |
| Deployment status / gas | `1` / `780850` |
| Deployer | `0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266` |
| Settlement tx | `0x5f751178d2494bce38c9fc5ece6f76d388f696abee29091bda40ac204a8e3d98` |
| Settlement block | `2` |
| Settlement status / gas / logs | `1` / `296915` / `1` |
| Commitment hash | `0x833d2ce7c04f19efe7cbfcca7a6490c5fe990534ac2584c551a6adcbb8719112` |
| Settlement reference | `0x8be41fadee95802789b559d9cd257811af75d79151757bed23b4dcc77b4bf063` |
| Approval reference | `0xe65eff27e3a8f81412177ceb2d7c934b7948df3e315271bcf4043bd3583083c6` |
| Project / amount | `PROJECT-00021` / `1220025` millimes (1220.025 TND) |
| Event | `SettlementRecorded`, block 2, log index 0 |
| Runtime code hash | `0xa15a5f364e649f5ed3546183b92de13f974bebb8b8d5347b277e8061ff3f552b` |

Observed negative cases:

- Same request again: `FAILED`, error
  `"This commitment hash is already anchored on-chain; the duplicate request was
  not submitted."`, no new transaction.
- Non-settler key: `FAILED`, error
  `"Unauthorized() [0x82b42900]"`, no transaction hash.
- Unreachable RPC: `FAILED` with a reachability error, no transaction hash.

Raw evidence: `docs/evidence/anvil-settlement.json`.

## 5. Test results

### Solidity (Docker Foundry 1.9.0, solc 0.8.20)

```text
Ran 21 tests for contracts/test/TuniSovereignLedger.t.sol
21 passed; 0 failed; 0 skipped
```

### Python

```text
# Blockchain unit tests
35 passed

# Live Anvil tests (BALADIYA_LIVE_BLOCKCHAIN=1)
2 passed

# Full repository suite
98 passed, 3 skipped in 40.97s
```

The 3 skips are:

1. `tests/test_blockchain_live.py` (module-level opt-in skip, run separately
   with `BALADIYA_LIVE_BLOCKCHAIN=1`; both tests passed when enabled);
2. `tests/test_checkpoint_postgres.py` (requires an external PostgreSQL
   instance; unrelated to this workstream).

## 6. Security and privacy decisions

- All citizen PII stays off-chain. Only hashes, a public project code, amount,
  timestamp and executor address are anchored.
- `project_reference` is validated to prevent e-mail/free-text leakage.
- Private keys are read from environment variables only; no key appears in
  code, docs, evidence, logs or commits.
- Receipts are trusted only after `status == 1` and a matching decoded
  `SettlementRecorded` event in the same receipt.
- No transaction hash is returned when no transaction was broadcast.
- Duplicate settlements are refused before signing.
- `CONFIRMED` is never returned for a timeout, unreachable RPC, revert,
  mismatched commitment, missing block or missing event.
- The bridge can require a shared bearer token and limits body size to 64 KiB.
- The legacy `contracts/web3_zk_client.py` fallback that fabricated a
  transaction hash when Anvil was offline has been removed.

Detailed analysis: `docs/BLOCKCHAIN_PRIVACY.md`.

## 7. Integration status

- **Student 3:** `BALADIYA_SETTLEMENT_URL=http://127.0.0.1:8090/settle` plus
  `BALADIYA_SETTLEMENT_MODE=http`; existing `HttpSettlementAdapter` receives the
  exact receipt fields it already validates.
- **Student 1:** `SettlementReceipt.to_django_receipt()` maps to the existing
  `OnChainZKReceipt` fields. The model name is legacy; `public_inputs_json`
  explicitly records `proof_type = "salted-sha256-commitment"` and
  `is_zero_knowledge = false`.
- **Student 5:** `GET /health`, `GET /deployment` and
  `GET /settlements/<commitment>` provide read-only status for the dashboard.
- No shared Django/ML/agent/dashboard module was modified; changes are isolated
  to `contracts/`, `web3_service/`, `scripts/`, `tests/test_blockchain*`,
  `docs/BLOCKCHAIN*`, `docs/evidence/`, `foundry.toml`, `.env.example`,
  `requirements.txt` and the README blockchain note.

Full details: `docs/BLOCKCHAIN_INTEGRATION.md`.

## 8. Reproduction

```powershell
# Contract compile/test
docker run --rm -v "${PWD}:/work" -w /work --entrypoint forge `
  ghcr.io/foundry-rs/foundry:latest test -vv

# Python unit tests
python -m pytest tests/test_blockchain_service.py -q

# Local chain
docker run -d --rm --name baladiya-anvil -p 8545:8545 `
  --entrypoint anvil ghcr.io/foundry-rs/foundry:latest `
  --host 0.0.0.0 --chain-id 31337

$env:WEB3_RPC_URL = "http://127.0.0.1:8545"
$env:WEB3_PRIVATE_KEY = "<local anvil key>"
python -m web3_service.cli deploy --wait
$env:WEB3_CONTRACT_ADDRESS = "<printed address>"
python -m web3_service.cli settle --id 1001 --thread-id "baladiya-demo-001" `
  --proposal-id 21 --approval-id 5 --amount-tnd 1220.025 `
  --project-reference "PROJECT-00021"
```

## 9. Limitations and next steps

1. **No zero-knowledge proof.** A future ZK milestone would need a circuit,
   trusted setup (or transparent setup), witness generator, verifier contract
   and proof bytes; none are present.
2. **Local Anvil only.** The evidence is from chain id `31337`. A public testnet
   deployment needs funded keys, confirmation-depth policy, monitoring and a
   privacy review of amount/timestamp metadata.
3. **Settlement is not a payment rail.** Treasury disbursement remains outside
   the contract.
4. **Salt management.** A high-entropy salt must be stored off-chain with the
   settlement record; an empty/reused salt weakens hiding.
5. **Approval verification is off-chain.** The contract sees only a reference;
   the human approval workflow must remain authoritative.
6. **Anvil is ephemeral.** The committed evidence is a record of a real run;
   after restarting Anvil, re-deploy and re-collect evidence.

## 10. Pull request

PR **#4** is open against `integration` (not `main`):

`https://github.com/MedAminX/baladiya-trust-civic-ai/pull/4`

- head: `feature/blockchain`
- base: `integration`
- state at creation: open / mergeable

The branch must not be merged into `main` directly, and no other student's
branch was modified.
