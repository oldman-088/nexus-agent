"""Test doubles: a scripted model connection."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from typing import Any

from app.connections.base import (
    ConnectionCapabilities,
    ConnectionFailure,
    ConnectionHealth,
    GenerationChunk,
    GenerationRequest,
    GenerationResult,
    ToolCall,
    collect,
)

Step = str | ConnectionFailure | list[ToolCall] | Callable[[GenerationRequest], Any]


class ScriptedConnection:
    """Answers from a script, one entry per model call. Records every request it receives."""

    kind = "local"

    def __init__(
        self,
        script: list[Step],
        *,
        native_tools: bool = False,
        kind: str = "local",
        chunk: int = 7,
        hold: asyncio.Event | None = None,
    ) -> None:
        self.id = "conn_fake"
        self.kind = kind  # type: ignore[assignment]
        self.script = list(script)
        self.native = native_tools
        self.requests: list[GenerationRequest] = []
        self.chunk = chunk
        self.hold = hold  # when set, the stream waits on it (to test cancellation)
        self.cancelled = False

    async def capabilities(self) -> ConnectionCapabilities:
        return ConnectionCapabilities(
            streaming="supported",
            native_tool_calling="supported" if self.native else "unsupported",
            structured_output="unsupported",
            multimodal_input="unsupported",
            usage_reporting="unsupported",
            agent_mode="unsupported",
            max_concurrency=1,
            max_prompt_chars=100_000,
        )

    async def health(self) -> ConnectionHealth:
        return ConnectionHealth(state="ok")

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        return await collect(self.stream(request))

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        self.requests.append(request)
        step = self.script.pop(0) if self.script else "FINAL: (script exhausted)"
        if callable(step):
            step = step(request)
        if isinstance(step, ConnectionFailure):
            raise step
        try:
            if self.hold is not None:
                yield GenerationChunk(text="FINAL: partial ")
                await self.hold.wait()
            if isinstance(step, list):
                yield GenerationChunk(result=GenerationResult(tool_calls=step))
                return
            for i in range(0, len(step), self.chunk):
                yield GenerationChunk(text=step[i : i + self.chunk])
            yield GenerationChunk(result=GenerationResult(content=""))
        except asyncio.CancelledError:
            self.cancelled = True
            raise
