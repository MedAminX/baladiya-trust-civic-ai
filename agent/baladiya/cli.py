"""Command-line runner and documentation-friendly demo.

Examples
--------
Run the full demo (interrupt -> human approval -> settlement)::

    python -m agent.baladiya.cli demo

Run one proposal and inspect the pending approval::

    python -m agent.baladiya.cli run --proposal 21 --thread baladiya-demo-001

Resume it::

    python -m agent.baladiya.cli resume --thread baladiya-demo-001 --decision APPROVED

Use PostgreSQL checkpointing (requires a running database)::

    python -m agent.baladiya.cli demo --backend postgres
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import uuid
from typing import Any

from .api import get_workflow_status, project_result
from .config import Settings
from .dependencies import BaladiyaServices
from .graph import create_runtime, resume_workflow, run_workflow


def _print(payload: Any) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))


def _services() -> BaladiyaServices:
    return BaladiyaServices.create(Settings.from_env())


def command_run(args: argparse.Namespace) -> int:
    with create_runtime(_services(), backend=args.backend) as runtime:
        thread_id = args.thread or f"baladiya-{uuid.uuid4().hex[:10]}"
        result = run_workflow(
            runtime,
            proposal_id=args.proposal,
            thread_id=thread_id,
            proposal_text=args.text,
            proposal_source="cli",
        )
        projected = get_workflow_status(runtime, thread_id) or project_result(result)
        _print(projected)
        if projected.get("approval_status") == "PENDING":
            print(
                f"\nHuman approval required. Resume with:\n"
                f"  python -m agent.baladiya.cli resume --thread {thread_id} "
                f"--decision APPROVED --backend {args.backend}"
            )
    return 0


def command_resume(args: argparse.Namespace) -> int:
    services = _services()
    with create_runtime(services, backend=args.backend) as runtime:
        result = resume_workflow(
            runtime,
            thread_id=args.thread,
            decision=args.decision,
            approver_ref=args.approver,
            comment=args.comment,
        )
        _print(project_result(result))
    return 0


def command_status(args: argparse.Namespace) -> int:
    services = _services()
    with create_runtime(services, backend=args.backend) as runtime:
        status = get_workflow_status(runtime, args.thread)
        if status is None:
            print(f"No checkpoint found for thread {args.thread!r}.", file=sys.stderr)
            return 1
        _print(status)
    return 0


def command_demo(args: argparse.Namespace) -> int:
    services = _services()
    with create_runtime(services, backend=args.backend) as runtime:
        print("== 1. High-anomaly proposal: interrupt before settlement ==")
        thread_id = f"baladiya-demo-{uuid.uuid4().hex[:8]}"
        first = run_workflow(runtime, proposal_id=21, thread_id=thread_id, proposal_source="demo")
        _print(project_result(first))
        if first.get("approval_status") == "PENDING":
            print("\n== 2. Human auditor approves the pending request ==")
            resumed = resume_workflow(
                runtime,
                thread_id=thread_id,
                decision="APPROVED",
                approver_ref="auditor-kasserine-01",
                comment="Inspection anomaly reviewed; matching release accepted.",
            )
            _print(project_result(resumed))

        print("\n== 3. Clean proposal: no approval required ==")
        clean_thread = f"baladiya-clean-{uuid.uuid4().hex[:8]}"
        clean = run_workflow(runtime, proposal_id=18, thread_id=clean_thread, proposal_source="demo")
        _print(project_result(clean))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m agent.baladiya.cli")
    parser.add_argument("--log-level", default="WARNING")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run = subparsers.add_parser("run", help="Start a workflow")
    run.add_argument("--proposal", type=int, default=21)
    run.add_argument("--thread", default="")
    run.add_argument("--text", default="")
    run.add_argument("--backend", choices=["auto", "postgres", "memory"], default="memory")
    run.set_defaults(func=command_run)

    resume = subparsers.add_parser("resume", help="Resume an interrupted workflow")
    resume.add_argument("--thread", required=True)
    resume.add_argument("--decision", choices=["APPROVED", "REJECTED"], required=True)
    resume.add_argument("--approver", default="dashboard-auditor")
    resume.add_argument("--comment", default="")
    resume.add_argument("--backend", choices=["auto", "postgres", "memory"], default="memory")
    resume.set_defaults(func=command_resume)

    status = subparsers.add_parser("status", help="Read a checkpointed workflow status")
    status.add_argument("--thread", required=True)
    status.add_argument("--backend", choices=["auto", "postgres", "memory"], default="memory")
    status.set_defaults(func=command_status)

    demo = subparsers.add_parser("demo", help="Run the complete demo")
    demo.add_argument("--backend", choices=["auto", "postgres", "memory"], default="memory")
    demo.set_defaults(func=command_demo)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(level=getattr(logging, args.log_level.upper(), logging.WARNING))
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
