"""Shared pieces of the workforce engine."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connections.base import ChatMessage, GenerationRequest, ModelConnection
from app.connections.failover import FailoverConnection
from app.connections.gate import waiting_hook
from app.core import agent_permissions, retry_policy
from app.core.capacity import MAX_PARALLEL
from app.core.ids import new_id
from app.core.redact import hide_secrets
from app.db.base import Database
from app.db.models import (
    Agent,
    AgentMessage,
    AgentVersion,
    ExternalOperation,
    Mission,
    OperationRecovery,
    Organization,
    ProviderConnection,
    Run,
)
from app.events.store import EventBus, append_event, publish_ephemeral
from app.runtimes.context import RuntimeDeps
from app.services import external_ops as ext
from app.services.approvals import ApprovalHub
from app.services.audit import audit
from app.services.quality import get_quality
from app.software_team.gitrepo import Repo
from app.workforce.checkpoints import Checkpoints

if TYPE_CHECKING:
    from app.workforce.verify import Verifier

SOURCE = "software_team"
MAX_WORKERS = 50  # the most workers one mission may use

DEFAULT_LIMITS: dict[str, Any] = {
    "max_workers": MAX_PARALLEL,  # the manager decides inside this ceiling (a mission is held to MAX_WORKERS)
    "max_concurrency": MAX_PARALLEL,
    "sequential": 0,  # 1: one task at a time, in dependency order
    # re-plans after the merged parts fail the checks; then the mission waits for the owner
    "max_integration_replans": 2,
    "max_retries": 2,
    "max_replans": 1,
    "timeout_s": 1800,
    "max_review_rounds": 2,
    "call_timeout_s": 180,  # one answer from one model (a slow browser chat needs more)
    "call_retries": 2,
    "call_retry_wait_s": 30,
    "retry_backoff_s": 1.0,  # wait before the next attempt after a provider/unknown failure; doubles each time
    "retry_backoff_max_s": 30,
    "stall_s": 600,  # a running task with no sign of life for this long is taken away and given out again
    "recovery_backoff_s": 15,  # wait before checking an unknown outcome; doubles after every check
    "recovery_backoff_max_s": 600,
    "recovery_max_checks": 8,  # after this many checks only the owner can settle it
    "recovery_replan": 1,  # 1: the manager may free tasks that do not need an unknown result; 0: they all wait
    "require_real_model": 0,  # 1: an agent whose connection is only the built-in demo model is never given a task
    "worker_steps": 0,  # 0: a worker answers once with its files; n>0: it works in up to n steps with tools
    "recall_chars": 2000,  # memory and knowledge shown to a worker that holds the search tools; 0 turns it off
    "session_timeout_s": 1800,  # working time of one session; waiting for the owner is not counted
    "session_tokens": 400_000,  # estimated tokens one session may send and receive
}
HARD_CAPS: dict[str, int] = {
    "max_workers": MAX_PARALLEL,  # a mission may ask for at most MAX_WORKERS (checked when it is created)
    "max_concurrency": MAX_PARALLEL,
    "sequential": 1,
    "max_integration_replans": 5,
    "max_retries": 5,
    "max_replans": 3,
    "timeout_s": 14_400,
    "max_review_rounds": 5,
    "call_timeout_s": 1800,
    "call_retries": 5,
    "call_retry_wait_s": 300,
    "retry_backoff_s": 60,
    "retry_backoff_max_s": 600,
    "recovery_backoff_s": 600,
    "recovery_backoff_max_s": 3600,
    "require_real_model": 1,
    "worker_steps": 30,
    "recall_chars": 8000,
    "session_timeout_s": 14_400,
    "session_tokens": 2_000_000,
    "recovery_max_checks": 20,
    "recovery_replan": 1,
    "stall_s": 7200,
}
TERMINAL = {"completed", "completed_with_warnings", "failed", "cancelled"}


class MissionHeld(Exception):
    """Raised inside an ``mtx`` write to drop it: the mission was paused or ended while the engine worked."""


WAITING_FOR_OWNER = {"awaiting_clarification", "awaiting_plan_approval", "paused"}

ConnectionBuilder = Callable[[AsyncSession, ProviderConnection], Awaitable[ModelConnection]]


@dataclass
class WorkforceDeps:
    db: Database
    bus: EventBus
    approvals: ApprovalHub
    build_connection: ConnectionBuilder
    repos_dir: Path
    verifier: Verifier | None = None  # runs a worker's check commands in the sandbox (None: not available)
    tools: RuntimeDeps | None = None  # the chat runtime's tool layer, for a worker's platform tools

    @property
    def checkpoints(self) -> Checkpoints:
        return Checkpoints(self.repos_dir.parent / "sessions")


@dataclass
class Member:
    agent_id: str
    name: str
    role: str
    capabilities: list[str]
    enabled: bool
    spec: dict[str, Any]
    color: str


NON_WORKERS = ("manager", "reviewer", "leader")  # never given tasks, never open or merge pull requests


@dataclass
class MissionCtx:
    mission_id: str
    organization_id: str
    run_id: str
    team_pattern: str
    repo: Repo
    members: list[Member]
    team_id: str = ""
    temporary: bool = False  # the members are a mission team formed by the manager (workers may be recruited into it)
    live: dict[str, tuple[str, asyncio.Task[None]]] = field(default_factory=dict)  # task id -> (agent id, asyncio task)
    stop_reason: dict[str, str] = field(default_factory=dict)  # task id -> why it was cancelled
    excluded_s: float = 0.0
    # calls of the manager and leaders that are not part of a task (planning, reports, summary): an emergency stop
    # cancels them too. ``stops`` counts the stops, so a call about to start cannot slip past one.
    manager_calls: set[asyncio.Task[str]] = field(default_factory=set)
    stopped_calls: set[asyncio.Task[str]] = field(default_factory=set)
    stops: int = 0
    pausing: bool = False  # a working session stops at its next step boundary (its state is saved)
    call_timeout_s: float = 180.0
    call_retries: int = 2  # resends after a link failure that gave no answer
    call_retry_wait_s: float = 30.0  # a dropped browser tab needs about this long to reconnect
    activity: dict[str, float] = field(default_factory=dict)  # task id -> last sign of life (monotonic)
    squads: dict[str, list[str]] = field(default_factory=dict)  # leader agent id -> the workers it leads
    directives: dict[str, str] = field(default_factory=dict)  # task id -> the leader's directive for the worker
    leader_notes: dict[str, str] = field(default_factory=dict)  # task id -> the leader's assessment of a final failure
    # connections with an unsettled outcome in this mission: other work prefers somebody else
    doubtful_connections: set[str] = field(default_factory=set)
    require_real: bool = False  # mock (demo-model) agents are not given tasks
    mock_agents: set[str] = field(default_factory=set)  # agents whose connection is the built-in demo model
    human_waiting: int = 0  # approvals the owner has not answered yet (the watchdog does not blame workers for that)
    merge_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    started: float = field(default_factory=time.monotonic)
    checked: dict[str, list[str]] = field(default_factory=dict)  # commands that passed, by branch head

    @property
    def manager(self) -> Member | None:
        return next((m for m in self.members if m.role == "manager"), None)

    @property
    def reviewer(self) -> Member | None:
        return next((m for m in self.members if m.role == "reviewer"), None)

    @property
    def leaders(self) -> list[Member]:
        return [m for m in self.members if m.role == "leader"]

    def leader_of(self, agent_id: str) -> Member | None:
        """The team leader responsible for this worker (None when the worker reports straight to the manager)."""
        return next((m for m in self.leaders if agent_id in self.squads.get(m.agent_id, [])), None)

    @property
    def workers(self) -> list[Member]:
        return [m for m in self.members if m.role not in NON_WORKERS]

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
    """One transaction: mission columns, the mirrored run row, events (agent id, task id) and extra writes.

    The engine's status never overrides the owner's pause or a mission that has ended: the engine may have read the
    mission before the owner paused it (a planner answer that arrives after a pause, for example). A pause only gives
    way to an ending (failed, cancelled). ``extra`` sees the status that stands and can stop the write
    (``MissionHeld``)."""
    async with deps.db.session() as s:
        m = await s.get(Mission, ctx.mission_id)
        if m is None:
            return
        wanted = (mission or {}).get("status")
        if (
            wanted is not None
            and wanted != m.status
            and (m.status in TERMINAL or (m.status == "paused" and wanted not in TERMINAL))
        ):
            mission = {k: v for k, v in (mission or {}).items() if k != "status"}
            run_status = None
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
    dedup_key: str | None = None,
    delivered: bool = False,
) -> None:
    """The engine speaks on the message bus as the team's agents (persisted, then announced).

    ``dedup_key`` makes a repeated send (a retry, a resumed attempt) a no-op; ``delivered`` marks a message the
    recipient takes right away (the engine hands the work over in the same step).
    """
    async with deps.db.session() as s:
        if dedup_key:
            seen = (
                await s.execute(
                    select(AgentMessage.id).where(
                        AgentMessage.organization_id == ctx.organization_id, AgentMessage.dedup_key == dedup_key
                    )
                )
            ).first()
            if seen is not None:
                return
        now = time.time()
        msg = AgentMessage(
            id=new_id("amsg"),
            dedup_key=dedup_key,
            status="delivered" if delivered else "sent",
            delivered_at=now if delivered else None,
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


async def ack_messages(deps: WorkforceDeps, ctx: MissionCtx, *dedup_keys: str) -> None:
    """The recipient finished with these messages: mark them acknowledged (idempotent)."""
    async with deps.db.session() as s:
        now = time.time()
        for m in (
            await s.execute(
                select(AgentMessage).where(
                    AgentMessage.organization_id == ctx.organization_id, AgentMessage.dedup_key.in_(dedup_keys)
                )
            )
        ).scalars():
            if m.status != "acked":
                m.status, m.acked_at, m.delivered_at = "acked", now, m.delivered_at or now
        await s.commit()


class PermissionDenied(Exception):
    """An agent tried an action its role (or its own permission setting) does not allow."""

    def __init__(self, permission: str, message: str) -> None:
        super().__init__(message)
        self.permission, self.message = permission, message


async def current_spec(deps: WorkforceDeps, member: Member) -> dict[str, Any]:
    """The member's spec with what the owner has taken away since the mission began. Never more than it began with."""
    async with deps.db.session() as s:
        agent = await s.get(Agent, member.agent_id)
        if agent is None or agent.deleted_at is not None:
            return {**member.spec, "tools": [], "permissions": {"deny": sorted(agent_permissions.ALL_ACTIONS)}}
        saved = await load_member_spec(s, agent)
    tools = [t for t in member.spec.get("tools", []) if t in saved.get("tools", [])]
    permissions = agent_permissions.narrowest(member.spec.get("permissions"), saved.get("permissions"))
    return {**member.spec, "tools": tools, "permissions": permissions}


async def require_permission(
    deps: WorkforceDeps, ctx: MissionCtx, member: Member, permission: str, *, task_id: str | None = None
) -> None:
    """The backend's check before an agent acts. A refusal is written to the audit log and raised; nothing the model
    wrote is consulted, only the member's role in this team and the permissions saved on the agent."""
    now = await current_spec(deps, member)
    if permission in agent_permissions.effective(member.role, now.get("permissions")):
        return
    message = f"{member.name} ({member.role}) is not permitted to {permission}."
    async with deps.db.session() as s:
        await audit(
            s,
            ctx.organization_id,
            "permission.denied",
            agent_id=member.agent_id,
            target_type="mission",
            target_id=ctx.mission_id,
            details={"permission": permission, "role": member.role, "team_id": ctx.team_id, "task_id": task_id},
        )
        await s.commit()
    raise PermissionDenied(permission, message)


_unused_key = ext.unused_key
_guarantee = ext.guarantee_of


def _weakest(guarantees: list[tuple[str, str | None]]) -> tuple[str, str | None]:
    """The promise the whole path can keep: one connection that cannot recognise a repeat makes it ``none``."""
    modes = [m for m, _ in guarantees]
    epoch = next((e for _m, e in guarantees if e), None)
    if "none" in modes:
        return "none", None
    return ("provider", epoch) if "provider" in modes else ("stateless", None)


def _lazy_build(deps: WorkforceDeps, row: ProviderConnection) -> Any:
    """Builds a fallback connection only when the failover wrapper reaches it."""

    async def build() -> Any:
        async with deps.db.session() as s:
            return await deps.build_connection(s, row)

    return build


def _pack(system: str, prompt: str) -> str:
    """What is stored of a request: everything the provider is sent as content, so a repeat can be the same bytes."""
    return json.dumps({"v": 1, "system": system, "prompt": prompt}, ensure_ascii=False)


def _unpack(stored: str | None) -> tuple[str | None, str | None]:
    """(system, prompt) of a stored request. A row written before the system message was kept holds the prompt only."""
    if not stored:
        return None, None
    try:
        data = json.loads(stored)
    except ValueError:
        return None, stored
    if isinstance(data, dict) and data.get("v") == 1 and isinstance(data.get("prompt"), str):
        return (data["system"] if isinstance(data.get("system"), str) else None), data["prompt"]
    return None, stored


async def _stored_request(deps: WorkforceDeps, organization_id: str, op_key: str) -> str | None:
    """The request text kept for an operation (whether or not it is being reconciled), or None."""
    async with deps.db.session() as s:
        return (
            await s.execute(
                select(ExternalOperation.request).where(
                    ExternalOperation.organization_id == organization_id, ExternalOperation.op_key == op_key
                )
            )
        ).scalar_one_or_none()


async def _pinned(deps: WorkforceDeps, organization_id: str, op_key: str) -> tuple[str | None, str | None] | None:
    """(stored request, connection) of an operation that is being reconciled; None for every other call."""
    async with deps.db.session() as s:
        found = (
            await s.execute(
                select(ExternalOperation.request, OperationRecovery.connection_id)
                .join(OperationRecovery, OperationRecovery.operation_id == ExternalOperation.id)
                .where(ExternalOperation.organization_id == organization_id, ExternalOperation.op_key == op_key)
            )
        ).first()
    return (found[0], found[1]) if found else None


async def call_role(
    deps: WorkforceDeps,
    ctx: MissionCtx,
    member: Member,
    prompt: str,
    *,
    task_id: str | None = None,
    timeout_s: float | None = None,
    purpose: str | None = None,
) -> str:
    """One single-turn call to a member's connection (see ``_call_role``). While the call waits for its turn on a
    connection that serves only so many requests at once, the task keeps counting as alive: a queue is not a stall."""

    def alive() -> None:
        if task_id:
            ctx.activity[task_id] = time.monotonic()

    token = waiting_hook.set(alive)
    try:
        return await _call_role(deps, ctx, member, prompt, task_id=task_id, timeout_s=timeout_s, purpose=purpose)
    finally:
        waiting_hook.reset(token)


async def _call_role(
    deps: WorkforceDeps,
    ctx: MissionCtx,
    member: Member,
    prompt: str,
    *,
    task_id: str | None = None,
    timeout_s: float | None = None,
    purpose: str | None = None,
) -> str:
    """One single-turn call to a member's connection; the text streams live as agent.stream (fresh message id).

    ``purpose`` names this invocation inside its mission (``plan:r0:...``, ``review:<pr>:first``...). With the mission
    id it is the call's stable identity: the same invocation, retried or resumed, always has the same key, so the ledger
    and the provider can recognise it. A call without a purpose has no identity: it is still made, but an uncertain
    delivery is never resent (nothing could prove a second copy would not be a duplicate)."""
    from app.connections.base import ConnectionFailure
    from app.core.ids import new_id as nid

    async with deps.db.session() as s:
        fake = (await get_quality(s, ctx.organization_id)).fake_secrets
    prompt = hide_secrets(prompt, fake)  # no prompt of a mission carries a credential, wherever it was picked up
    key = f"{ctx.mission_id}:{purpose}" if purpose else None
    op_key = f"model:{key}" if key else None
    pinned = await _pinned(deps, ctx.organization_id, op_key) if op_key else None
    if pinned is not None:
        # This operation was once in doubt. A repeat is the SAME request: the same text, to the same connection.
        prompt = _unpack(pinned[0])[1] or prompt

    async with deps.db.session() as s:
        agent = await s.get(Agent, member.agent_id)
        conn_id = member.spec.get("connection_id")
        primary_id = str(conn_id or "")
        if pinned is not None and pinned[1]:
            conn_id = pinned[1]
        row = await s.get(ProviderConnection, conn_id) if conn_id else None
        if agent is None or row is None or row.organization_id != ctx.organization_id or not row.enabled:
            failure = ConnectionFailure(
                "no_connection", f"{member.name} has no usable connection.", uncertain=pinned is not None
            )
            if pinned is not None and op_key:
                failure.operation = (op_key, str(conn_id))
            raise failure
        conn = await deps.build_connection(s, row)
        guarantees: list[tuple[str, str | None]] = [await _guarantee(conn)]
        # The owner's fallback policy for this agent (the same list a chat run uses). Never a silent switch: the
        # failover wrapper refuses uncertain deliveries and pages that need a person, and a switch is recorded below.
        fallbacks: list[tuple[str, Any]] = []
        allow_fallback = pinned is None and bool(
            retry_policy.clean(member.spec.get("retry_policy")).get("use_fallback", True)
        )
        for fid in [
            str(x) for x in (member.spec.get("fallback_connection_ids") or []) if str(x) != row.id and allow_fallback
        ]:
            frow = await s.get(ProviderConnection, fid)
            if frow is None or frow.organization_id != ctx.organization_id or not frow.enabled:
                continue
            fallbacks.append((fid, _lazy_build(deps, frow)))
            try:  # a fallback is part of the path the request may take: its guarantee counts too
                guarantees.append(await _guarantee(await deps.build_connection(s, frow)))
            except ConnectionFailure:
                guarantees.append(("none", None))
        sent_to = row.id
        if fallbacks:
            conn = FailoverConnection(conn, fallbacks)
    system = "\n".join(
        x
        for x in (
            f"You are {member.name}.",
            f"Role: {member.spec.get('role', '')}" if member.spec.get("role") else "",
            f"Specialization: {member.spec['specialization']}" if member.spec.get("specialization") else "",
            f"Skills: {', '.join(member.spec['skills'])}" if member.spec.get("skills") else "",
            f"Responsibilities: {member.spec['responsibilities']}" if member.spec.get("responsibilities") else "",
            member.spec.get("instructions", ""),
        )
        if x
    )
    if op_key:
        # A request that was sent before is sent again as it was: the system message too is the stored one, not one
        # rebuilt from the agent as it is now (its instructions may have been edited in between).
        kept = _unpack(pinned[0] if pinned is not None else await _stored_request(deps, ctx.organization_id, op_key))[0]
        if kept is not None:
            system = kept
    message_id = nid("msg")
    offset = 0
    parts: list[str] = []
    usage: dict[str, int] | None = None  # what the provider reports; never invented
    asked = time.monotonic()
    if task_id:
        ctx.activity[task_id] = time.monotonic()
    # What this provider really guarantees about a repeated request. Nothing is assumed: an unknown kind is "unsafe".
    ledger, epoch = _weakest(guarantees)
    op: ext.Begin | None = None
    if op_key:
        op = await ext.begin(
            deps.db,
            organization_id=ctx.organization_id,
            key=op_key,
            kind="model_call",
            target=sent_to,
            idempotency=ledger,
            epoch=epoch,
            agent_id=member.agent_id,
            run_id=ctx.run_id,
            mission_id=ctx.mission_id,
            task_id=task_id,
            input_value=prompt,
            request_text=_pack(system, prompt),
        )
        if op.action == "replay" and isinstance(op.output, str):
            return op.output  # this very request was already answered and nobody used the answer yet
        if op.action == "conflict":
            raise ConnectionFailure(
                "operation_conflict",
                "This request's identity was already used for different content. It was not sent.",
            )
        if op.action in ("confirmed", "replay"):  # done, but no text of the answer exists: never ask again to find out
            raise ConnectionFailure(
                "result_unavailable",
                "The owner confirmed this request was delivered, but its answer was never recorded. It was not sent "
                "again and no answer is invented. Supply the answer when resolving, or authorise a replay.",
            )
        if op.action == "blocked":
            blocked = ConnectionFailure(
                "outcome_unknown",
                "The earlier request may already have reached the provider and this provider cannot recognise a "
                "repeat, so it was not sent again. Check the result, then resume.",
                uncertain=True,
            )
            blocked.operation = (op_key, sent_to)
            raise blocked
    # A resumed attempt that was interrupted or left in doubt is not offered to a fallback: only the primary.
    if op is not None and op.resume_key and isinstance(conn, FailoverConnection):
        conn = conn.primary
    # The agent's own retry policy governs how often a failed send is repeated, inside what the mission allows
    # (``call_retries`` is the team/system ceiling, so the effective number is the smaller of the two).
    policy = retry_policy.effective(member.spec.get("retry_policy"), {"max_retries": ctx.call_retries})
    link_retries = policy.max_retries if policy.allows("provider") else 0
    own_cap = retry_policy.clean(member.spec.get("retry_policy")).get("backoff_max_s")
    used_keys: list[str] = list(op.transport_keys) if op_key and op is not None else []
    # An interrupted or uncertain attempt is repeated under the key it was really sent with; anything else under the
    # first key this operation never used. Never a random one.
    current: str | None = None
    if key:
        current = (op.resume_key if op is not None and op.resume_key else None) or _unused_key(key, used_keys)
    resend_same_key = False
    # Whether some earlier send of this operation may have arrived. A provider that recognises keys (or none at all)
    # keeps that doubt until it answers for the request itself: a later send that never got there proves nothing.
    in_doubt = bool(op is not None and op.resume_key and ledger != "stateless")
    for attempt in range(link_retries + 1):
        if key and attempt > 0 and not resend_same_key:
            current = _unused_key(key, used_keys)
        if op_key and current:
            await ext.note_sent(deps.db, organization_id=ctx.organization_id, key=op_key, transport_key=current)
            if current not in used_keys:
                used_keys.append(current)
        request = GenerationRequest(
            messages=[ChatMessage(role="system", content=system), ChatMessage(role="user", content=prompt)],
            timeout_s=timeout_s or ctx.call_timeout_s,
            # After a failure that never reached the provider a new key is right (the bridge answers a repeated key
            # with the first, failed request). After an UNCERTAIN delivery the SAME key is the only safe resend: the
            # provider then answers with the original request instead of delivering a second copy.
            idempotency_key=current,
            new_conversation=True,  # every mission prompt carries all it needs; one task never reads another's chat
        )
        try:
            async for chunk in conn.stream(request):
                if task_id:
                    ctx.activity[task_id] = time.monotonic()  # heartbeat: the worker is alive and talking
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
                if chunk.result is not None:
                    usage = chunk.result.usage
                    if chunk.result.content:
                        # The final text is the answer. A chat page redraws while it writes, so the pieces streamed
                        # for the live view need not add up to it (files would be merged with holes in them).
                        parts[:] = [chunk.result.content]
            break
        except ConnectionFailure as exc:
            if ledger != "stateless":
                if exc.answered:
                    in_doubt = False
                elif in_doubt:
                    exc.uncertain = True
                in_doubt = in_doubt or exc.uncertain
            # The link broke before any answer arrived (a browser tab that dropped and reconnects): wait for it and
            # send again. Once text has streamed the answer may be half-delivered, so that is left to the caller.
            may_resend = (not exc.uncertain) or (key is not None and ledger in ("provider", "stateless"))
            if parts or attempt >= link_retries or not (exc.uncertain or exc.retryable) or not may_resend:
                if parts and not exc.answered:
                    exc.uncertain = True  # half an answer arrived: the request certainly got there
                if op_key:
                    unsure = exc.uncertain
                    await ext.finish(
                        deps.db,
                        organization_id=ctx.organization_id,
                        key=op_key,
                        status="unknown" if unsure else "failed",
                        error={"code": str(exc.code), "message": exc.message},
                        agent_id=member.agent_id,
                    )
                    if unsure:
                        exc.operation = (op_key, getattr(conn, "in_doubt_id", None) or sent_to)
                raise
            resend_same_key = bool(exc.uncertain and ledger == "provider")
            if task_id:
                ctx.activity[task_id] = time.monotonic()
            wait = ctx.call_retry_wait_s * (attempt + 1)
            await asyncio.sleep(min(wait, float(own_cap)) if own_cap is not None else wait)
    if not "".join(parts).strip():
        # The provider finished and said nothing usable. Its request is settled (not in doubt, and a repeat is not
        # offered): there is no result for the task, and the failure says so.
        if op_key:
            await ext.finish(
                deps.db,
                organization_id=ctx.organization_id,
                key=op_key,
                status="failed",
                error={"code": "EMPTY_MODEL_RESPONSE", "message": "The model finished but gave no answer."},
                agent_id=member.agent_id,
            )
        raise ConnectionFailure("EMPTY_MODEL_RESPONSE", "The model finished but gave no answer.", answered=True)
    used = getattr(conn, "fallback_used", None) or sent_to  # who really answered
    if op_key:
        await ext.finish(
            deps.db,
            organization_id=ctx.organization_id,
            key=op_key,
            status="succeeded",
            output="".join(parts).strip(),
            agent_id=member.agent_id,
            answered_by=used,
        )
    answer = "".join(parts).strip()
    received = {
        "connection_id": used,
        "kind": conn.kind,
        "chars": len(answer),
        "duration_ms": int((time.monotonic() - asked) * 1000),
        "usage": usage,
    }
    await mtx(deps, ctx, events=[("provider.response.received", received, member.agent_id, task_id)])
    if used != primary_id:  # the answer came from a configured fallback: say so
        await mtx(
            deps,
            ctx,
            events=[
                (
                    "connection.fallback_used",
                    {"agent_id": member.agent_id, "from_connection_id": primary_id, "to_connection_id": used},
                    member.agent_id,
                    task_id,
                )
            ],
        )
    return answer
