"""When a model-and-tools loop must stop. No I/O, no model, no database: the loop counts, this decides.

Used by the worker's working session (``workforce.session``) and, behind ``NEXUS_SHARED_LOOP_POLICY`` (off by default),
by chat runs (``runtimes.native``). See docs/ARCHITECTURE_EXECUTION.md."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

MAX_REPEATS = 2  # the same call a third time, among the last RECENT calls, is a loop
RECENT = 8


def call_key(tool: str, arguments: Any) -> str:
    return f"{tool}:{json.dumps(arguments, sort_keys=True, default=str)}"


def remember(recent: list[str], key: str) -> list[str]:
    return [*recent, key][-RECENT:]


@dataclass(frozen=True)
class Limits:
    """``None`` means that this loop does not have that limit."""

    max_steps: int
    max_tool_calls: int | None = None
    timeout_s: float | None = None
    max_tokens: int | None = None

    def stop(self, *, steps: int = 0, active_s: float = 0.0, tokens: int = 0) -> str | None:
        """Asked before another step is started: the reason not to start it."""
        if steps >= self.max_steps:
            return "STEP_LIMIT"
        if self.timeout_s is not None and active_s > self.timeout_s:
            return "RUN_TIMEOUT"
        if self.max_tokens is not None and tokens >= self.max_tokens:
            return "TOKEN_LIMIT"
        return None

    def refuse_call(self, *, calls: int, recent: list[str], key: str) -> str | None:
        """Asked before a tool is called: the reason not to call it."""
        if self.max_tool_calls is not None and calls >= self.max_tool_calls:
            return "TOOL_LIMIT"
        if recent.count(key) >= MAX_REPEATS:
            return "LOOP_DETECTED"
        return None
