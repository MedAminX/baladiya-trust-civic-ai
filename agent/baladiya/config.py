"""Environment-driven configuration for the Baladiya-Trust agent.

No credential is ever hard-coded.  Every setting can be overridden through the
environment, which keeps the Docker Compose stack and the unit tests isolated
from each other.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Literal

CheckpointBackend = Literal["auto", "postgres", "memory"]
LlmMode = Literal["auto", "groq", "mock"]
SettlementMode = Literal["auto", "http", "fixture"]


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = _env(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _database_url() -> str:
    explicit = _env("BALADIYA_DATABASE_URL") or _env("DATABASE_URL")
    if explicit:
        return explicit
    user = _env("POSTGRES_USER", "postgres")
    password = _env("POSTGRES_PASSWORD", "postgres")
    host = _env("POSTGRES_HOST", "localhost")
    port = _env("POSTGRES_PORT", "5432")
    name = _env("POSTGRES_DB", "tunisovereign_db")
    return f"postgresql://{user}:{password}@{host}:{port}/{name}"


@dataclass(frozen=True)
class Settings:
    """Runtime settings with safe defaults for local development."""

    checkpoint_backend: CheckpointBackend = "auto"
    database_url: str = field(default_factory=_database_url)
    llm_mode: LlmMode = "auto"
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    groq_timeout_s: float = 20.0
    groq_max_retries: int = 2
    settlement_mode: SettlementMode = "auto"
    settlement_url: str = ""
    settlement_timeout_s: float = 10.0
    data_file: str = ""
    similarity_threshold: float = 0.55
    duplicate_threshold: float = 0.85
    max_clarification_attempts: int = 2
    default_citizen_secret: str = "fixture-citizen-secret-kas-001"
    election_id: str = "BALADIYA-2026"
    log_level: str = "INFO"

    @classmethod
    def from_env(cls) -> "Settings":
        backend = _env("BALADIYA_CHECKPOINT_BACKEND", "auto").lower()
        if backend not in {"auto", "postgres", "memory"}:
            backend = "auto"
        llm_mode = _env("BALADIYA_LLM_MODE", "auto").lower()
        if llm_mode not in {"auto", "groq", "mock"}:
            llm_mode = "auto"
        settlement_mode = _env("BALADIYA_SETTLEMENT_MODE", "auto").lower()
        if settlement_mode not in {"auto", "http", "fixture"}:
            settlement_mode = "auto"
        return cls(
            checkpoint_backend=backend,  # type: ignore[arg-type]
            database_url=_database_url(),
            llm_mode=llm_mode,  # type: ignore[arg-type]
            groq_api_key=_env("GROQ_API_KEY"),
            groq_model=_env("GROQ_MODEL", "llama-3.3-70b-versatile"),
            groq_timeout_s=_env_float("GROQ_TIMEOUT_S", 20.0),
            groq_max_retries=_env_int("GROQ_MAX_RETRIES", 2),
            settlement_mode=settlement_mode,  # type: ignore[arg-type]
            settlement_url=_env("BALADIYA_SETTLEMENT_URL"),
            settlement_timeout_s=_env_float("BALADIYA_SETTLEMENT_TIMEOUT_S", 10.0),
            data_file=_env("BALADIYA_DATA_FILE"),
            similarity_threshold=_env_float("BALADIYA_SIMILARITY_THRESHOLD", 0.55),
            duplicate_threshold=_env_float("BALADIYA_DUPLICATE_THRESHOLD", 0.85),
            max_clarification_attempts=_env_int("BALADIYA_MAX_CLARIFICATIONS", 2),
            default_citizen_secret=_env(
                "BALADIYA_DEFAULT_CITIZEN_SECRET", "fixture-citizen-secret-kas-001"
            ),
            election_id=_env("BALADIYA_ELECTION_ID", "BALADIYA-2026"),
            log_level=_env("BALADIYA_LOG_LEVEL", "INFO"),
        )

    @property
    def llm_is_configured(self) -> bool:
        return bool(self.groq_api_key)

    @property
    def should_use_mock_llm(self) -> bool:
        return self.llm_mode == "mock" or not self.llm_is_configured
