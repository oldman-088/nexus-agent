"""Shared pieces of the native runtime: dependencies, per-run context, persistence helper, control-flow errors."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.connections.base import ModelConnection, StateHint
from app.db.base import Database
from app.db.models import Run
from app.events.store import EventBus, append_event
from app.sandbox.manager import SandboxManager
from app.services.approvals import ApprovalHub
from app.tools.gateway import ToolGateway
from app.tools.registry import ToolDef

ConnectionResolver = Callable[[AsyncSession, Run, StateHint], Awaitable[ModelConnection]]


@dataclass
class RuntimeDeps:
    db: Database
    bus: EventBus
    gateway: ToolGateway
    approvals: ApprovalHub
    resolve_connection: ConnectionResolver
    step_timeout_s: float = 180.0
    shared_loop_policy: bool = False
    sandbox: SandboxManager | None = None
    # builds a connection by id; used for the agent's fallback connections
    resolve_by_id: Callable[..., Awaitable[Any]] | None = None
    # the organization's own tools (MCP), looked up per run
    extra_tools: Callable[[str], Awaitable[dict[str, ToolDef]]] | None = None


class RunEnded(Exception):
    """The run reached a terminal or paused state; the state change and its event are already committed."""


@dataclass
class RunCtx:
    run_id: str
    organization_id: str
    agent_id: str
    agent_name: str
    spec: dict[str, Any]
    conversation_id: str | None
    user_id: str | None
    connection_kind: str = ""
    state: dict[str, Any] = field(default_factory=dict)
    excluded_s: float = 0.0  # time spent waiting for a person; not counted against the run's time limit
    started_mono: float = field(default_factory=time.monotonic)
    # A mission worker borrows the tool layer inside a run it does not own: that run's status and state are the
    # mission engine's, and events carry the task. An approval is waited for exactly as in a chat run.
    owns_run: bool = True
    task_id: str | None = None
    event_prefix: str = ""

    @property
    def active_s(self) -> float:
        return float(self.state.get("active_s", 0.0))

    def add_active(self, seconds: float) -> None:
        self.state["active_s"] = self.active_s + max(0.0, seconds)


DEFAULT_STATE: dict[str, Any] = {
    "scratch": [],
    "step": 0,
    "tool_calls": 0,
    "recent": [],
    "attempt": 0,
    "active_s": 0.0,
    "pending": None,
}


async def tx(
    deps: RuntimeDeps,
    ctx: RunCtx,
    *,
    status: str | None = None,
    events: list[tuple[str, dict[str, Any]]] | None = None,
    output: str | None = None,
    error: dict[str, Any] | None = None,
    finished: bool = False,
    save_state: bool = True,
    extra: Callable[[AsyncSession], Awaitable[None]] | None = None,
) -> None:
    """One transaction: update the run row, append events (outbox), run extra writes. Commit publishes the events."""
    async with deps.db.session() as s:
        run = await s.get(Run, ctx.run_id)
        if run is None:
            return
        now = time.time()
        if not ctx.owns_run:
            status, save_state = None, False
        if status is not None:
            run.status = status
        if save_state:
            run.state = dict(ctx.state)
        if output is not None:
            run.output = output
        if error is not None:
            run.error = error
        if finished:
            run.finished_at = now
        if ctx.owns_run:
            run.heartbeat_at = now
            s.add(run)
        await s.flush()
        for event_type, payload in events or []:
            if ctx.event_prefix and "tool" in payload:
                payload = {**payload, "tool": ctx.event_prefix + str(payload["tool"])}
            await append_event(
                s,
                organization_id=ctx.organization_id,
                event_type=event_type,
                payload=payload,
                run_id=ctx.run_id,
                agent_id=ctx.agent_id,
                task_id=ctx.task_id,
            )
        if extra is not None:
            await extra(s)
        await s.commit()
