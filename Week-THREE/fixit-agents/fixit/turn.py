"""Active time and tool accounting for a single conversation turn."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from time import monotonic

from fixit.router import Route

TOOL_LIMIT = 6


class TurnLimit(Exception):
    """A turn ran out of time or tool calls."""


@dataclass
class Turn:
    deadline: float
    demo_settings: tuple[Path, bool] | None = None
    classification: tuple[Route | None, str | None] = (None, None)
    calls: list[str] = field(default_factory=list)
    resumed_question: bool = False
    rejected: bool = False
    lock: Lock = field(default_factory=Lock)

    def check_deadline(self) -> None:
        if monotonic() >= self.deadline:
            raise TurnLimit("Turn deadline reached")

    def count_tool(self, name: str) -> None:
        with self.lock:
            self.check_deadline()
            if name == "ask_human" and self.resumed_question:
                self.resumed_question = False
                return
            if len(self.calls) >= TOOL_LIMIT:
                raise TurnLimit("Tool call budget exhausted")
            self.calls.append(name)

    def pause_snapshot(self) -> dict:
        with self.lock:
            return {
                "remaining": max(0, self.deadline - monotonic()),
                "calls": list(self.calls),
            }
