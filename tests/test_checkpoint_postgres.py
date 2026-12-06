from __future__ import annotations

import os
import uuid
from dataclasses import replace

import pytest

from agent.baladiya.api import get_workflow_status
from agent.baladiya.data_source import InMemoryRepository
from agent.baladiya.dependencies import BaladiyaServices
from agent.baladiya.graph import create_runtime, resume_workflow, run_workflow

URL = os.getenv("BALADIYA_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(
    not URL,
    reason="Set BALADIYA_TEST_DATABASE_URL to run the real PostgreSQL checkpoint test.",
)


def test_postgres_checkpoint_survives_runtime_restart(settings, tmp_path):
    data_file = tmp_path / "baladiya-pg-data.json"
    thread_id = f"pg-checkpoint-{uuid.uuid4().hex[:8]}"

    repository_one = InMemoryRepository(persist_path=data_file)
    services_one = BaladiyaServices(
        settings=replace(settings, checkpoint_backend="postgres"),
        repository=repository_one,
    )
    with create_runtime(
        services_one, backend="postgres", database_url=URL
    ) as runtime_one:
        first = run_workflow(runtime_one, 21, thread_id=thread_id)
        assert first["approval_status"] == "PENDING"
        first_status = get_workflow_status(runtime_one, thread_id)
        assert first_status is not None
        assert first_status["status"] == "AWAITING_HUMAN_APPROVAL"
        approval_id = first_status["approval_id"]
        assert approval_id

    # Simulated process restart: new repository object, new checkpointer
    # connection, same PostgreSQL database and same JSON side-store.
    repository_two = InMemoryRepository(persist_path=data_file)
    services_two = BaladiyaServices(
        settings=replace(settings, checkpoint_backend="postgres"),
        repository=repository_two,
    )
    with create_runtime(
        services_two, backend="postgres", database_url=URL
    ) as runtime_two:
        restored = get_workflow_status(runtime_two, thread_id)
        assert restored is not None
        assert restored["status"] == "AWAITING_HUMAN_APPROVAL"
        assert restored["approval_id"] == approval_id

        resumed = resume_workflow(
            runtime_two,
            thread_id=thread_id,
            decision="APPROVED",
            approver_ref="auditor-postgres",
        )
        assert resumed["final_result"]["status"] == "SETTLED"
        assert resumed["final_result"]["approval_id"] == approval_id
