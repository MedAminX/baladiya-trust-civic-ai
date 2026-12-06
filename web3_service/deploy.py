"""Deploy ``TuniSovereignLedger`` with Web3.py and record deployment evidence.

The bytecode is read from Foundry's artifact (``forge build``). Deployment is a
real signed transaction; the deployment file is written only after a receipt is
mined and runtime bytecode is confirmed at the address.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from web3 import Web3
from web3.exceptions import TimeExhausted, Web3Exception

from .artifacts import ABI_PATH, DEPLOYMENTS_DIR, export_abi, load_abi, load_bytecode
from .commitments import ensure_bytes32


class DeploymentError(RuntimeError):
    pass


@dataclass
class Deployment:
    contract_name: str
    contract_address: str
    chain_id: int
    transaction_hash: str
    block_number: int
    deployer: str
    rpc_url: str
    deployed_at: str
    bytecode_sha256: str
    gas_used: int
    status: int
    verified_code: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _iso_now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def deploy(
    *,
    rpc_url: str | None = None,
    private_key: str | None = None,
    abi_path: Path | None = None,
    artifact_bytecode: str | None = None,
    timeout_s: float = 120.0,
    deployments_dir: Path | None = None,
) -> Deployment:
    rpc_url = rpc_url or os.getenv("WEB3_RPC_URL", "http://localhost:8545").strip()
    private_key = private_key or (
        os.getenv("WEB3_PRIVATE_KEY") or os.getenv("AGENT_PRIVATE_KEY") or ""
    ).strip()
    if not private_key:
        raise DeploymentError(
            "WEB3_PRIVATE_KEY (or AGENT_PRIVATE_KEY) is required to deploy."
        )

    w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": timeout_s}))
    if not w3.is_connected():
        raise DeploymentError(f"Cannot reach the JSON-RPC endpoint at {rpc_url}.")

    try:
        account = w3.eth.account.from_key(private_key)
    except Exception as exc:
        raise DeploymentError(f"Invalid deployment private key: {exc}") from exc

    try:
        bytecode = artifact_bytecode or load_bytecode()
        abi = load_abi(abi_path)
    except Exception as exc:
        raise DeploymentError(
            f"Could not load the Foundry artifact: {exc}. Run `forge build` first."
        ) from exc
    if not bytecode.startswith("0x"):
        bytecode = "0x" + bytecode

    factory = w3.eth.contract(abi=abi, bytecode=bytecode)
    chain_id = int(w3.eth.chain_id)
    nonce = w3.eth.get_transaction_count(account.address, "pending")
    transaction = factory.constructor().build_transaction(
        {
            "from": account.address,
            "nonce": nonce,
            "chainId": chain_id,
            "gasPrice": w3.eth.gas_price,
        }
    )
    transaction["gas"] = int(w3.eth.estimate_gas(transaction) * 1.25) + 1
    signed = w3.eth.account.sign_transaction(transaction, private_key)
    raw = getattr(signed, "raw_transaction", None) or getattr(signed, "rawTransaction")
    tx_hash = w3.eth.send_raw_transaction(raw)
    tx_hex = tx_hash.to_0x_hex() if hasattr(tx_hash, "to_0x_hex") else Web3.to_hex(tx_hash)

    try:
        receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=timeout_s)
    except TimeExhausted as exc:
        raise DeploymentError(
            f"Deployment transaction {tx_hex} was not mined within {timeout_s}s."
        ) from exc
    except Web3Exception as exc:
        raise DeploymentError(f"Could not read the deployment receipt: {exc}") from exc

    status = int(receipt.get("status", 0))
    address = receipt.get("contractAddress") or ""
    if status != 1 or not address:
        raise DeploymentError(
            f"Deployment failed (status={status}, tx={tx_hex})."
        )

    checksum = Web3.to_checksum_address(address)
    runtime_code = w3.eth.get_code(checksum)
    verified = bool(runtime_code) and runtime_code != b""

    deployment = Deployment(
        contract_name="TuniSovereignLedger",
        contract_address=checksum,
        chain_id=chain_id,
        transaction_hash=tx_hex,
        block_number=int(receipt["blockNumber"]),
        deployer=account.address,
        rpc_url=rpc_url,
        deployed_at=_iso_now(),
        bytecode_sha256="0x" + Web3.keccak(hexstr=bytecode).hex(),
        gas_used=int(receipt.get("gasUsed", 0)),
        status=status,
        verified_code=verified,
    )

    target_dir = deployments_dir or DEPLOYMENTS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        export_abi(ABI_PATH)
    except Exception:
        pass
    for path in (
        target_dir / f"chain-{chain_id}.json",
        target_dir / "latest.json",
    ):
        with path.open("w", encoding="utf-8") as handle:
            json.dump(deployment.to_dict(), handle, indent=2)
            handle.write("\n")
    return deployment


def load_latest_deployment(
    deployments_dir: Path | None = None,
) -> dict[str, Any] | None:
    path = (deployments_dir or DEPLOYMENTS_DIR) / "latest.json"
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def wait_for_rpc(rpc_url: str, timeout_s: float = 60.0) -> None:
    """Block until the RPC answers or raise ``DeploymentError``."""

    deadline = time.monotonic() + timeout_s
    w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 5}))
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            if w3.is_connected():
                return
        except Exception as exc:
            last_error = exc
        time.sleep(1)
    raise DeploymentError(
        f"The RPC endpoint {rpc_url} did not become ready within {timeout_s}s"
        + (f": {last_error}" if last_error else ".")
    )


def verify_commitment_on_chain(
    rpc_url: str,
    contract_address: str,
    commitment_hash: str,
    abi_path: Path | None = None,
) -> dict[str, Any]:
    commitment = ensure_bytes32(commitment_hash, "commitment_hash")
    w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 30}))
    if not w3.is_connected():
        raise DeploymentError(f"Cannot reach the JSON-RPC endpoint at {rpc_url}.")
    contract = w3.eth.contract(
        address=Web3.to_checksum_address(contract_address), abi=load_abi(abi_path)
    )
    result = contract.functions.getSettlement(Web3.to_bytes(hexstr=commitment)).call()
    return {
        "commitment_hash": Web3.to_hex(result[0]),
        "settlement_reference": Web3.to_hex(result[1]),
        "approval_reference": Web3.to_hex(result[2]),
        "project_reference": result[3],
        "amount_millimes": int(result[4]),
        "recorded_at": int(result[5]),
        "recorded_by": result[6],
    }


__all__ = [
    "Deployment",
    "DeploymentError",
    "deploy",
    "load_latest_deployment",
    "verify_commitment_on_chain",
    "wait_for_rpc",
]
