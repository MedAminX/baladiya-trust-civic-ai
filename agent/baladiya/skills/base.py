"""Common Skill protocol.

Skills are deliberately small, pure-Python and framework-agnostic so that they
can be imported by the LangGraph workflow, the FastMCP server and the pytest
suite without booting Django.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class SkillError(ValueError):
    """Raised when a Skill receives invalid input."""


class BaseAgentSkill(ABC):
    name: str = "base"
    version: str = "1.0.0"
    description: str = ""

    @abstractmethod
    def execute(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        """Run the skill and return a JSON-serialisable dictionary."""

    def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        """Alias kept for compatibility with the starter template's skills."""
        return self.execute(*args, **kwargs)

    def metadata(self) -> dict[str, str]:
        return {
            "name": self.name,
            "version": self.version,
            "description": self.description,
        }
