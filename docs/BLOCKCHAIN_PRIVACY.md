# Blockchain Privacy, Commitments and Threat Model

This note defines exactly what the Baladiya-Trust settlement layer publishes and
what it deliberately keeps off-chain. It is the reference for the claim made in
the final report: **the project uses salted SHA-256 commitments, not
zero-knowledge proofs.**

## 1. Public on-chain data

`TuniSovereignLedger.recordSettlement` publishes only:

| Field | Example | Why it is safe |
| :--- | :--- | :--- |
| `commitmentHash` | `0x833d...9112` | Hash of an off-chain witness; not reversible |
| `settlementReference` | `0x8be4...f063` | Opaque hash of `thread_id / proposal_id / request id` |
| `approvalReference` | `0xe65e...83c6` | Opaque hash of the human approval id/code, or policy exemption |
| `projectReference` | `PROJECT-00021` | Public project code only |
| `amountMillimes` | `1220025` | Public budget amount (1220.025 TND) |
| `recordedAt` | `1796569134` | Block timestamp |
| `recordedBy` | `0xf39F...2266` | Settlement executor address |

Anyone can read these values and the `SettlementRecorded` event forever.

## 2. Data that must stay off-chain

Never send any of the following to the contract, the bridge logs or the
evidence collector:

- citizen names, national ID numbers, phone numbers, e-mail addresses;
- home addresses, GPS coordinates of residences, plot identifiers;
- identity documents, signatures, photos or inspection evidence files;
- free-text Darja requests that may contain personal details;
- private keys, API keys, database URLs, tokens;
- internal approval comments or auditor identities when they are not already
  public.

The Python layer rejects e-mail addresses and free-form strings in
`project_reference`; the contract enforces only length and non-emptiness, so the
off-chain validator is the real privacy boundary. Do not bypass it.

## 3. Plain hash vs salted commitment vs ZK proof

These three constructions are **not** interchangeable.

### 3.1 Plain hash

`H(message)` is a deterministic digest. It provides integrity: changing the
message changes the digest. It does **not** hide a low-entropy message. If an
attacker can guess the message (for example a small set of project codes or
amounts), they can recompute the hash and confirm the guess. A plain hash also
reveals equality: the same message always gives the same digest.

### 3.2 Salted commitment (used here)

`C = SHA-256(canonical_json({domain, project_reference, settlement_reference,
approval_reference, amount_millimes, salt}))`

- **Binding** - the author cannot change the payload without changing `C`.
- **Hiding (conditional)** - a high-entropy random salt makes dictionary
  guessing infeasible. If the salt is empty or reused, the commitment degrades
  towards a plain hash.
- **Selective disclosure** - an auditor with the payload and the salt can
  recompute `C` and compare it with the chain. Without the salt, the payload is
  not revealed.
- **Not a proof of truth** - the commitment proves *what* was anchored, not
  that the underlying approval, residency or invoice is valid.

The witness used by `web3_service.commitments.build_commitment_hash` is
canonical JSON (sorted keys, compact separators). Student 3 may supply its own
`commitment` in the `SettlementRequest`; the service accepts a well-formed
32-byte value and anchors it alongside the settlement reference. The salt is an
off-chain secret and must be stored with the settlement record, not on-chain.

### 3.3 Zero-knowledge proof (not used)

A genuine ZK proof would let a prover convince a verifier that a statement is
true (for example, "this citizen is a resident and the amount is within the
approved quota") **without revealing the witness**, using a circuit, a proving
key, a witness generator and an on-chain verifier contract.

This repository does **not** implement any of that. There is:

- no arithmetic circuit or R1CS/PLONK constraint system;
- no trusted setup or proving/verification key;
- no witness generator;
- no `verifyProof` function or verifier contract;
- no proof bytes in the transaction.

Therefore the code, the ABI, the receipts and the report must never describe the
commitment as "zero-knowledge". The existing starter name
`OnChainZKReceipt` is a database model name inherited from the template; the
service writes `proof_type = "salted-sha256-commitment"` and
`is_zero_knowledge = false` into `public_inputs_json`.

## 4. Threat model

| Threat | Mitigation | Residual risk |
| :--- | :--- | :--- |
| Unauthorized party anchors a fake settlement | Owner-managed settler allow-list; `Unauthorized` revert | Compromised settler key can anchor valid-looking records |
| Duplicate payment reference | Unique commitment and settlement reference | A different off-chain request can still describe the same payment |
| Tampering with approved amount after the fact | Amount is in the commitment witness and stored on-chain | Off-chain database can still be edited; chain shows the anchored value |
| Citizen re-identification from chain data | Only hashes, public project code, amount, timestamp, executor | Amount + timestamp + project can narrow candidates; avoid small cohorts |
| Dictionary attack on a commitment | Optional high-entropy salt kept off-chain | Empty/reused salt weakens hiding |
| RPC/provider censorship or outage | Receipt timeout and explicit `FAILED`; no fake confirmation | Service cannot settle while the RPC is down |
| Private key leak | Keys only from environment; never logged or written to evidence | Local Anvil keys are public test keys; production needs a secret manager |
| Malicious HTTP caller | Optional bearer token; strict body size/JSON/schema validation | The bridge is intended for localhost/private network use |
| Replay after chain reorg | Receipt status + event decoded from the same receipt | Local Anvil has no meaningful reorg risk; public chains need confirmation depth |

## 5. Operational rules

1. Use a dedicated settler key, not the Django superuser key.
2. Keep `WEB3_PRIVATE_KEY` in `.env` or a secret manager; never commit it.
3. Authorize a settler only after the human approval workflow is live.
4. Store the commitment salt and the full off-chain settlement record in the
   backend database, access-controlled.
5. Publish only public project codes (for example `PROJECT-00021`).
6. Treat the chain as an audit anchor, not as a database or a payment rail.
7. If a settlement is wrong, anchor a correction record; do not attempt to
   delete history.
8. When moving to a public testnet/mainnet, wait for several confirmations and
   review the privacy impact of amount/timestamp metadata.

## 6. Verification procedure for auditors

Given an off-chain settlement record and its salt:

1. Rebuild canonical JSON with the documented domain and fields.
2. Compute `SHA-256`.
3. Compare with `getSettlement(commitmentHash).commitmentHash` and with the
   `SettlementRecorded` event.
4. Compare `settlementReference`, `approvalReference`, `projectReference` and
   `amountMillimes`.
5. Check `recordedBy` is an authorized settler at that block.

If the recomputed hash matches, the anchored record has not been altered. This
still does **not** prove that the underlying invoice or approval decision was
correct; that remains a human governance responsibility.
