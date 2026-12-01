"""Shared pieces of the workforce engine."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connections.base import ChatMessage, GenerationRequest, ModelConnection
from app.core.capacity import MAX_PARALLEL
from app.core.ids import new_id
from app.db.base import Database
from app.db.models import Agent, AgentMessage, AgentVersion, Mission, Organization, ProviderConnection, Run
from app.events.store import EventBus, append_event, publish_ephemeral
from app.services.approvals import ApprovalHub
from app.software_team.gitrepo import Repo

SOURCE = "software_team"
DEFAULT_LIMITS: dict[str, Any] = {
    "max_workers": MAX_PARALLEL,  # the manager decides inside this ceiling
    "max_concurrency": MAX_PARALLEL,
    "max_retries": 2,
    "max_replans": 1,
    "timeout_s": 1800,
    "max_review_rounds": 2,
}
HARD_CAPS: dict[str, int] = {
    "max_workers": MAX_PARALLEL,
    "max_concurrency": MAX_PARALLEL,
    "max_retries": 5,
    "max_replans": 3,
    "timeout_s": 14_400,
    "max_review_rounds": 5,
}
TERMINAL = {"completed", "failed", "cancelled"}
WAITING_FOR_OWNER = {"awaiting_clarification", "awaiting_plan_approval", "paused"}

ConnectionBuilder = Callable[[AsyncSession, ProviderConnection], Awaitable[ModelConnection]]


@dataclass
class WorkforceDeps:
    db: Database
    bus: EventBus
    approvals: ApprovalHub
    build_connection: ConnectionBuilder
    repos_dir: Path


@dataclass
class Member:
    agent_id: str
    name: str
    role: str
    capabilities: list[str]
    enabled: bool
    spec: dict[str, Any]
    color: str


@dataclass
class MissionCtx:
    mission_id: str
    organization_id: str
    run_id: str
    team_pattern: str
    repo: Repo
    members: list[Member]
    live: dict[str, tuple[str, asyncio.Task[None]]] = field(default_factory=dict)  # task id -> (agent id, asyncio task)
    stop_reason: dict[str, str] = field(default_factory=dict)  # task id -> why it was cancelled
    excluded_s: float = 0.0
    merge_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    started: float = field(default_factory=time.monotonic)

    @property
    def manager(self) -> Member | None:
        return next((m for m in self.members if m.role == "manager"), None)

    @property
    def reviewer(self) -> Member | None:
        return next((m for m in self.members if m.role == "reviewer"), None)

    @property
    def workers(self) -> list[Member]:
        return [m for m in self.members if m.role not in ("manager", "reviewer")]

    def team_roster(self) -> list[tuple[str, list[str]]]:
        return [(m.role, m.capabilities) for m in self.workers]

    def roles(self) -> set[str]:
        out: set[str] = set()
        for m in self.workers:
            out.add(m.role)
            out.update(m.capabilities)
        return out


async def load_member_spec(session: AsyncSession, agent: Agent) -> dict[str, Any]:
    v = (
        await session.execute(
            select(AgentVersion).where(AgentVersion.agent_id == agent.id, AgentVersion.version == agent.current_version)
        )
    ).scalar_one()
    return dict(v.spec)


async def mtx(
    deps: WorkforceDeps,
    ctx: MissionCtx,
    *,
    mission: dict[str, Any] | None = None,
    run_status: str | None = None,
    events: list[tuple[str, dict[str, Any], str | None, str | None]] | None = None,
    extra: Callable[[AsyncSession], Awaitable[None]] | None = None,
    output: str | None = None,
    error: dict[str, Any] | None = None,
    finished: bool = False,
) -> None:
    """One transaction: mission columns, the mirrored run row, events (agent id, task id) and extra writes."""
    async with deps.db.session() as s:
        m = await s.get(Mission, ctx.mission_id)
        if m is None:
            return
        for k, v in (mission or {}).items():
            setattr(m, k, v)
        run = await s.get(Run, ctx.run_id)
        if run is not None:
            now = time.time()
            if run_status:
                run.status = run_status
            if output is not None:
                run.output = output
            if error is not None:
                run.error = error
            if finished:
                run.finished_at = now
            run.heartbeat_at = now
            await s.flush()
        for event_type, payload, agent_id, task_id in events or []:
            await append_event(
                s,
                organization_id=ctx.organization_id,
                event_type=event_type,
                payload=payload,
                run_id=ctx.run_id,
                agent_id=agent_id,
                task_id=task_id,
                source_runtime=SOURCE,
            )
        if extra is not None:
            await extra(s)
        await s.commit()


async def emergency_engaged(deps: WorkforceDeps, organization_id: str) -> bool:
    async with deps.db.session() as s:
        org = await s.get(Organization, organization_id)
        return bool(org and (org.settings or {}).get("emergency_stop"))


async def post_message(
    deps: WorkforceDeps,
    ctx: MissionCtx,
    *,
    kind: str,
    sender: str,
    recipient: str | None,
    content: str,
    topic: str | None = None,
) -> None:
    """The engine speaks on the message bus as the team's agents (persisted, then announced)."""
    async with deps.db.session() as s:
        msg = AgentMessage(
            id=new_id("amsg"),
            organization_id=ctx.organization_id,
            kind=kind,
            sender_agent_id=sender,
            recipient_agent_id=recipient,
            topic=topic,
            mission_id=ctx.mission_id,
            correlation_id=ctx.mission_id,
            content=content[:8000],
        )
        s.add(msg)
        await s.flush()
        await append_event(
            s,
            organization_id=ctx.organization_id,
            event_type="message.sent",
            run_id=ctx.run_id,
            agent_id=sender,
            source_runtime=SOURCE,
            payload={
                "message_id": msg.id,
                "kind": kind,
                "sender": sender,
                "recipient": recipient,
                "topic": topic,
                "mission_id": ctx.mission_id,
                "correlation_id": ctx.mission_id,
            },
        )
        await s.commit()


async def call_role(
    deps: WorkforceDeps,
    ctx: MissionCtx,
    member: Member,
    prompt: str,
    *,
    task_id: str | None = None,
    timeout_s: float = 180.0,
    key: str | None = None,
) -> str:
    """One single-turn call to a member's connection; the text streams live as agent.stream (fresh message id)."""
    from app.connections.base import ConnectionFailure
    from app.core.ids import new_id as nid

    async with deps.db.session() as s:
        agent = await s.get(Agent, member.agent_id)
        conn_id = member.spec.get("connection_id")
        row = await s.get(ProviderConnection, conn_id) if conn_id else None
        if agent is None or row is None or row.organization_id != ctx.organization_id or not row.enabled:
            raise ConnectionFailure("no_connection", f"{member.name} has no usable connection.")
        conn = await deps.build_connection(s, row)
    system = "\n".join(
        x
        for x in (
            f"You are {member.name}.",
            f"Role: {member.spec.get('role', '')}" if member.spec.get("role") else "",
            member.spec.get("instructions", ""),
        )
        if x
    )
    request = GenerationRequest(
        messages=[ChatMessage(role="system", content=system), ChatMessage(role="user", content=prompt)],
        timeout_s=timeout_s,
        idempotency_key=key,
    )
    message_id = nid("msg")
    offset = 0
    parts: list[str] = []
    async for chunk in conn.stream(request):
        if chunk.text:
            parts.append(chunk.text)
            publish_ephemeral(
                deps.bus,
                organization_id=ctx.organization_id,
                event_type="agent.stream",
                run_id=ctx.run_id,
                agent_id=member.agent_id,
                source_runtime=SOURCE,
                task_id=task_id,
                payload={"message_id": message_id, "offset": offset, "text": chunk.text},
            )
            offset += len(chunk.text)
    return "".join(parts).strip()
