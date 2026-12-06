"""Dependency container used by graph nodes and the demo CLI."""

from __future__ import annotations

from dataclasses import dataclass, field

from .config import Settings
from .data_source import InMemoryRepository, get_repository
from .llm import GroqProposalInterpreter, build_interpreter
from .services import calculate_funding, estimate_cost
from .settlement import SettlementAdapter, build_settlement_adapter
from .skills import (
    DarjaProposalClustererSkill,
    QuadraticFundingMathSkill,
    ZKSoulboundResidencyVoterSkill,
)


@dataclass
class BaladiyaServices:
    settings: Settings
    repository: InMemoryRepository
    clusterer: DarjaProposalClustererSkill = field(default_factory=DarjaProposalClustererSkill)
    qf_skill: QuadraticFundingMathSkill = field(default_factory=QuadraticFundingMathSkill)
    zk_skill: ZKSoulboundResidencyVoterSkill = field(
        default_factory=ZKSoulboundResidencyVoterSkill
    )
    llm: GroqProposalInterpreter | None = None
    settlement: SettlementAdapter | None = None

    def __post_init__(self) -> None:
        if self.llm is None:
            self.llm = build_interpreter(self.settings)
        if self.settlement is None:
            self.settlement = build_settlement_adapter(self.settings)

    @classmethod
    def create(
        cls,
        settings: Settings | None = None,
        repository: InMemoryRepository | None = None,
        **overrides: object,
    ) -> "BaladiyaServices":
        resolved = settings or Settings.from_env()
        repo = repository or get_repository()
        return cls(settings=resolved, repository=repo, **overrides)

    def estimate_for(self, proposal: dict, **kwargs: object):
        return estimate_cost(self.repository, proposal, **kwargs)

    def funding_for(self, proposal: dict, **kwargs: object):
        return calculate_funding(
            self.repository, proposal, skill=self.qf_skill, **kwargs
        )
