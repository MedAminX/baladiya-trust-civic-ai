"""Foundry artifact loading and ABI export helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
ARTIFACT_PATH = (
    ROOT / "contracts" / "out" / "TuniSovereignLedger.sol" / "TuniSovereignLedger.json"
)
ABI_PATH = ROOT / "contracts" / "abi" / "TuniSovereignLedger.json"
DEPLOYMENTS_DIR = ROOT / "contracts" / "deployments"


class ArtifactError(RuntimeError):
    pass


def load_artifact(path: Path | None = None) -> dict[str, Any]:
    artifact_path = path or ARTIFACT_PATH
    if not artifact_path.exists():
        raise ArtifactError(
            f"Foundry artifact not found at {artifact_path}. "
            "Run `forge build` first (see docs/BLOCKCHAIN.md)."
        )
    with artifact_path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def load_abi(path: Path | None = None) -> list[dict[str, Any]]:
    abi_path = path or ABI_PATH
    if abi_path.exists():
        with abi_path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if isinstance(payload, dict) and "abi" in payload:
            return list(payload["abi"])
        if isinstance(payload, list):
            return payload
        raise ArtifactError(f"Unsupported ABI file format: {abi_path}")
    return list(load_artifact()["abi"])


def load_bytecode(path: Path | None = None) -> str:
    artifact = load_artifact(path)
    bytecode = artifact.get("bytecode", {})
    if isinstance(bytecode, dict):
        bytecode = bytecode.get("object", "")
    bytecode = str(bytecode)
    if not bytecode.startswith("0x") or len(bytecode) <= 2:
        raise ArtifactError("The Foundry artifact does not contain deployable bytecode.")
    return bytecode


def export_abi(destination: Path | None = None) -> Path:
    target = destination or ABI_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    abi = load_artifact()["abi"]
    with target.open("w", encoding="utf-8") as handle:
        json.dump(abi, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    return target
