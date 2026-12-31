"""Command line interface for the blockchain settlement service."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from .artifacts import export_abi
from .client import LedgerClient
from .deploy import DeploymentError, deploy, verify_commitment_on_chain, wait_for_rpc
from .models import SettlementValidationError, instruction_from_agent_payload
from .service import SettlementService


def _print(payload: Any) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))


def _read_payload(path: str | None) -> dict[str, Any]:
    if not path or path == "-":
        raw = sys.stdin.read()
        source = "stdin"
    else:
        source = path
        raw = Path(path).read_text(encoding="utf-8")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SettlementValidationError(f"{source} is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise SettlementValidationError("The settlement payload must be a JSON object.")
    return payload


def _build_payload_from_args(args: argparse.Namespace) -> dict[str, Any]:
    if args.request_file:
        payload = _read_payload(args.request_file)
    else:
        payload = {}
    overrides = {
        "id": args.id,
        "thread_id": args.thread_id,
        "proposal_id": args.proposal_id,
        "approval_id": args.approval_id,
        "amount_tnd": args.amount_tnd,
        "amount_millimes": args.amount_millimes,
        "project_reference": args.project_reference,
        "commitment": args.commitment,
        "settlement_reference": args.settlement_reference,
        "approval_reference": args.approval_reference,
    }
    for key, value in overrides.items():
        if value is not None:
            payload[key] = value
    if getattr(args, "approval_required", None) is not None:
        payload["approval_required"] = args.approval_required
    return payload


def cmd_health(args: argparse.Namespace) -> int:
    client = LedgerClient(rpc_url=args.rpc_url, contract_address=args.contract_address)
    _print(client.health())
    return 0


def cmd_deploy(args: argparse.Namespace) -> int:
    rpc_url = args.rpc_url or os.getenv("WEB3_RPC_URL", "http://localhost:8545")
    if args.wait:
        wait_for_rpc(rpc_url, timeout_s=args.wait_timeout)
    deployment = deploy(
        rpc_url=rpc_url,
        private_key=args.private_key,
        timeout_s=args.timeout,
    )
    _print(deployment.to_dict())
    return 0 if deployment.verified_code else 1


def cmd_settle(args: argparse.Namespace) -> int:
    payload = _build_payload_from_args(args)
    instruction_from_agent_payload(payload)  # local fail-fast, no signing key touched
    client = LedgerClient(
        rpc_url=args.rpc_url,
        contract_address=args.contract_address,
        private_key=args.private_key,
    )
    service = SettlementService(client)
    receipt = service.settle(payload)
    _print(receipt.to_dict())
    return 0 if receipt.status == "CONFIRMED" else 1


def cmd_get(args: argparse.Namespace) -> int:
    client = LedgerClient(rpc_url=args.rpc_url, contract_address=args.contract_address)
    _print(client.get_settlement(args.commitment))
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    _print(
        verify_commitment_on_chain(
            args.rpc_url or os.getenv("WEB3_RPC_URL", "http://localhost:8545"),
            args.contract_address
            or os.getenv("WEB3_CONTRACT_ADDRESS")
            or os.getenv("CONTRACT_ADDRESS", ""),
            args.commitment,
        )
    )
    return 0


def cmd_export_abi(args: argparse.Namespace) -> int:
    destination = Path(args.output) if args.output else None
    _print({"abi_path": str(export_abi(destination))})
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m web3_service.cli",
        description="Baladiya-Trust settlement CLI (Student 4).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    health = subparsers.add_parser("health", help="Check RPC and contract health.")
    health.add_argument("--rpc-url", default=None)
    health.add_argument("--contract-address", default=None)
    health.set_defaults(func=cmd_health)

    deploy_cmd = subparsers.add_parser("deploy", help="Deploy the ledger contract.")
    deploy_cmd.add_argument("--rpc-url", default=None)
    deploy_cmd.add_argument("--private-key", default=None)
    deploy_cmd.add_argument("--timeout", type=float, default=120.0)
    deploy_cmd.add_argument("--wait", action="store_true", help="Wait for the RPC first.")
    deploy_cmd.add_argument("--wait-timeout", type=float, default=60.0)
    deploy_cmd.set_defaults(func=cmd_deploy)

    settle = subparsers.add_parser("settle", help="Submit one approved settlement.")
    settle.add_argument("--request-file", default=None, help="JSON file or '-' for stdin.")
    settle.add_argument("--id", type=int, default=None)
    settle.add_argument("--thread-id", default=None)
    settle.add_argument("--proposal-id", type=int, default=None)
    settle.add_argument("--approval-id", type=int, default=None)
    settle.add_argument("--approval-required", action=argparse.BooleanOptionalAction, default=None)
    settle.add_argument("--amount-tnd", default=None)
    settle.add_argument("--amount-millimes", type=int, default=None)
    settle.add_argument("--project-reference", default=None)
    settle.add_argument("--commitment", default=None)
    settle.add_argument("--settlement-reference", default=None)
    settle.add_argument("--approval-reference", default=None)
    settle.add_argument("--rpc-url", default=None)
    settle.add_argument("--contract-address", default=None)
    settle.add_argument("--private-key", default=None)
    settle.set_defaults(func=cmd_settle)

    get_cmd = subparsers.add_parser("get", help="Read an anchored settlement.")
    get_cmd.add_argument("commitment")
    get_cmd.add_argument("--rpc-url", default=None)
    get_cmd.add_argument("--contract-address", default=None)
    get_cmd.set_defaults(func=cmd_get)

    verify = subparsers.add_parser("verify", help="Verify a commitment on-chain.")
    verify.add_argument("commitment")
    verify.add_argument("--rpc-url", default=None)
    verify.add_argument("--contract-address", default=None)
    verify.set_defaults(func=cmd_verify)

    export_cmd = subparsers.add_parser("export-abi", help="Export the contract ABI.")
    export_cmd.add_argument("--output", default=None)
    export_cmd.set_defaults(func=cmd_export_abi)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (DeploymentError, SettlementValidationError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
