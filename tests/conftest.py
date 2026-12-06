from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.baladiya.config import Settings  # noqa: E402
from agent.baladiya.data_source import InMemoryRepository  # noqa: E402
from agent.baladiya.dependencies import BaladiyaServices  # noqa: E402


@pytest.fixture()
def settings() -> Settings:
    return replace(
        Settings.from_env(),
        checkpoint_backend="memory",
        llm_mode="mock",
        groq_api_key="",
        settlement_mode="fixture",
        settlement_url="",
        data_file="",
        similarity_threshold=0.55,
        duplicate_threshold=0.85,
        max_clarification_attempts=2,
        default_citizen_secret="fixture-citizen-secret-kas-001",
    )


@pytest.fixture()
def repository(tmp_path: Path) -> InMemoryRepository:
    return InMemoryRepository(persist_path=tmp_path / "baladiya-data.json")


@pytest.fixture()
def services(settings: Settings, repository: InMemoryRepository) -> BaladiyaServices:
    return BaladiyaServices(settings=settings, repository=repository)
