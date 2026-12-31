"""Contracts for future agent integrations. No external processes are started."""

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class AgentResult:
    summary: str
    successful: bool
    metadata: dict = field(default_factory=dict)


class AgentAdapter(Protocol):
    def execute(self, task: dict) -> AgentResult:
        """Execute a task when a future, explicitly enabled adapter is provided."""
        ...


AGENTS = ("Codex", "FreeBuff", "Claude", "Gemini", "OpenHands", "Antigravity")
