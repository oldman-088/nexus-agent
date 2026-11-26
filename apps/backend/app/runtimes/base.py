"""Runtime abstraction (spec 4.5)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from pydantic import BaseModel


class UnsupportedOperation(Exception):
    """The runtime does not support this operation (declared in ``capabilities``)."""

    def __init__(self, operation: str) -> None:
        super().__init__(operation)
        self.operation = operation


class RuntimeCapabilities(BaseModel):
    cancel: bool
    pause: bool
    resume: bool
    native_tools: bool
    text_action_protocol: bool
    checkpoints: bool


class RunSpec(BaseModel):
    run_id: str
    organization_id: str


@dataclass
class RunHandle:
    run_id: str
    task: asyncio.Task[None]
    extra: dict[str, Any] = field(default_factory=dict)

    async def wait(self) -> None:
        await asyncio.shield(self.task)


class RunState(BaseModel):
    run_id: str
    status: Literal["queued", "running", "waiting_approval", "paused", "completed", "failed", "cancelled"]
    step: int = 0
    pending: dict[str, Any] | None = None
    last_sequence: int = 0


class AgentRuntime(Protocol):
    name: str

    async def capabilities(self) -> RuntimeCapabilities: ...
    async def start(self, run: RunSpec) -> RunHandle: ...
    async def cancel(self, run_id: str) -> None: ...
    async def pause(self, run_id: str) -> None: ...
    async def resume(self, run_id: str, input: dict[str, Any] | None = None) -> None: ...
    async def get_state(self, run_id: str) -> RunState: ...
