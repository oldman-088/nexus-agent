"""Missions: create, owner actions (plan approval, pause, cancel, retry, reassign), emergency stop, PR views."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import capacity
from app.core.config import Settings
from app.core.ids import new_id
from app.core.rbac import AuthContext, require
from app.db.models import (
    Agent,
    AgentVersion,
    ExternalOperation,
    Mission,
    OperationRecovery,
    Organization,
    PullRequest,
    Review,
    Run,
    Task,
    TaskDependency,
    Team,
    TeamMember,
)
from app.events.store import append_event
from app.software_team import importer
from app.software_team.gitrepo import GitError, Repo, UnsafePath, safe_path
from app.workforce import readiness, recovery, schedule, verify
from app.workforce.context import DEFAULT_LIMITS, MAX_WORKERS, TERMINAL
from app.workforce.engine import WorkforceEngine

from . import mission_chat, policies
from .audit import audit
from .errors import AppError, NotFound
from .teams import check_ready, clean_limits, get_team

SOURCE = "software_team"
ACTIVE_STATES = (
    "planning",
    "awaiting_clarification",
    "awaiting_plan_approval",
    "running",
    "running_with_blocked_tasks",
    "recovering",
    "needs_intervention",
    "paused",
    "aggregating",
)


class MissionBody(BaseModel):
    team_id: str
    title: str = Field(min_length=1, max_length=200)
    objective: str = Field(min_length=1, max_length=8000)
    auto_approve_plan: bool = False
    limits: dict[str, float] = Field(default_factory=dict)
    # fixed: the whole chosen team works.
    # auto: the manager forms a temporary team of just the workers the mission needs.
    formation: Literal["fixed", "auto"] = "fixed"
    # Checks every change of this mission must pass, whether or not its worker asks for them.
    required_checks: list[str] = Field(default_factory=list, max_length=verify.MAX_COMMANDS)
    # Started from the manager chat: the request and the final report are saved in that conversation.
    conversation_id: str | None = None
    # An existing project (a folder or a git repository on this machine) the team works on. Its files are checked for
    # secrets first; what is left out is listed for the owner, who has to acknowledge it before the plan is approved.
    import_path: str | None = Field(default=None, max_length=1000)
    # parallel (default): tasks that do not depend on each other run together. sequential: one at a time.
    mode: Literal["parallel", "sequential"] = "parallel"


async def engaged(session: AsyncSession, org_id: str) -> bool:
    org = await session.get(Organization, org_id)
    return bool(org and (org.settings or {}).get("emergency_stop"))


async def _mission(session: AsyncSession, ctx: AuthContext, mission_id: str) -> Mission:
    m = await session.get(Mission, mission_id)
    if m is None or m.organization_id != ctx.organization_id:
        raise NotFound("Mission")
    return m


def mission_view(m: Mission) -> dict[str, Any]:
    return {
        "id": m.id,
        "team_id": m.team_id,
        "title": m.title,
        "objective": m.objective,
        "status": m.status,
        "auto_approve_plan": m.auto_approve_plan,
        "limits": m.limits,
        "plan_warnings": m.plan_warnings or [],
        "plan_revision": m.plan_revision,
        "clarification": m.clarification,
        "run_id": m.run_id,
        "conversation_id": m.conversation_id,
        "summary": m.summary,
        "error": m.error,
        "repo_path": m.repo_path,
        "pause_reason": m.pause_reason,
        "formation": (m.state or {}).get("formation", "fixed"),
        "formed": (m.state or {}).get("formed"),
        "import": (m.state or {}).get("import"),
        "exported": (m.state or {}).get("exported"),
        "integration_failure": (m.state or {}).get("integration_failure"),
        "squad_reports": (m.state or {}).get("squad_reports") or {},
        "replans": m.replans,
        "created_at": m.created_at,
        "started_at": m.started_at,
        "finished_at": m.finished_at,
    }


def task_state(t: Task, dep_status: list[str]) -> str:
    """What a task is doing right now, finer than its stored status (which stays the contract for old clients).

    ready: may start at once; waiting_dependency: a prerequisite is not done yet; blocked: a prerequisite failed or
    was cancelled, so it cannot start until the manager replans; retrying: it failed before and will be tried again.
    """
    if t.status != "pending":
        return t.status
    if t.attempts > 0 and t.error:
        return "retrying"
    if any(s in ("failed", "cancelled", "unresolved") for s in dep_status):
        return "blocked"
    return "ready" if all(s == "completed" for s in dep_status) else "waiting_dependency"


def task_view(t: Task, deps: list[str], state: str | None = None) -> dict[str, Any]:
    return {
        "state": state or t.status,
        "id": t.id,
        "key": t.key,
        "title": t.title,
        "description": t.description,
        "role": t.role,
        "status": t.status,
        "assigned_agent_id": t.assigned_agent_id,
        "attempts": t.attempts,
        "error": t.error,
        "branch": t.branch,
        "pr_id": t.pr_id,
        "generation": t.generation,
        "depends_on": deps,
        "started_at": t.started_at,
        "finished_at": t.finished_at,
    }


def pr_view(p: PullRequest) -> dict[str, Any]:
    return {
        "id": p.id,
        "mission_id": p.mission_id,
        "task_id": p.task_id,
        "number": p.number,
        "branch": p.branch,
        "base": p.base,
        "title": p.title,
        "body": p.body,
        "status": p.status,
        "additions": p.additions,
        "deletions": p.deletions,
        "files": p.files,
        "verdict": p.verdict,
        "merge_commit": p.merge_commit,
        "author_agent_id": p.author_agent_id,
        "created_at": p.created_at,
        "merged_at": p.merged_at,
    }


# ------------------------------------------------------------------------------------------ create
async def create_mission(
    session: AsyncSession, ctx: AuthContext, body: MissionBody, engine: WorkforceEngine, repos_dir: Any
) -> Mission:
    require(ctx, "missions:write")
    if await engaged(session, ctx.organization_id):
        raise AppError("emergency_stop_engaged", "The emergency stop is engaged. Clear it first.", 423)
    if await policies.policy_of(session, ctx.organization_id, "plan") == policies.DISABLED:
        raise AppError("operation_disabled", "Starting missions is turned off by the approval policy (plan).", 403)
    team = await get_team(session, ctx, body.team_id)
    members = list(
        (
            await session.execute(select(TeamMember).where(TeamMember.team_id == team.id).order_by(TeamMember.position))
        ).scalars()
    )
    agents = {
        a.id: a
        for a in (await session.execute(select(Agent).where(Agent.id.in_([m.agent_id for m in members])))).scalars()
    }
    if body.formation == "auto":
        # The manager picks the workers itself: a disabled worker is just not available, it does not block the mission.
        members = [m for m in members if m.role in ("manager", "reviewer", "leader") or agents[m.agent_id].enabled]
    if body.conversation_id:
        conv = await mission_chat.check_conversation(session, ctx, body.conversation_id)
        mission_chat.check_link(conv, {m.agent_id for m in members})
    check_ready(members, agents)
    manager = next(m for m in members if m.role == "manager")
    version = (
        await session.execute(
            select(AgentVersion).where(
                AgentVersion.agent_id == manager.agent_id,
                AgentVersion.version == agents[manager.agent_id].current_version,
            )
        )
    ).scalar_one()
    for m in members:
        a = agents[m.agent_id]
        spec = (
            await session.execute(
                select(AgentVersion.spec).where(
                    AgentVersion.agent_id == a.id, AgentVersion.version == a.current_version
                )
            )
        ).scalar_one()
        if not spec.get("connection_id"):
            raise AppError("member_no_connection", f"{a.name} has no connection assigned.", 422)
    import_plan = None
    if body.import_path:
        cfg = Settings.from_env()
        try:
            import_plan = await asyncio.to_thread(
                importer.collect,
                body.import_path.strip(),
                max_files=cfg.import_max_files,
                max_total_bytes=cfg.import_max_total_bytes,
                max_file_bytes=cfg.import_max_file_bytes,
            )
        except importer.ImportRefused as exc:
            raise AppError(exc.code, exc.message, 422) from exc
    refused = verify.parse_commands(body.required_checks)[1]
    if refused:
        raise AppError("invalid_check", f"A required check may not run: {refused[0].reason}", 422)
    limits = {**DEFAULT_LIMITS, **(team.limits or {}), **clean_limits(body.limits)}
    asked = clean_limits(body.limits)
    for name in ("max_workers", "max_concurrency"):
        if int(asked.get(name, 1)) > MAX_WORKERS:
            raise AppError("invalid_limit", f"{name} must be between 1 and {MAX_WORKERS}.", 422)
        limits[name] = min(int(limits[name]), MAX_WORKERS)  # a team saved with a higher number is held to the ceiling
    if body.mode == "sequential":
        limits["sequential"] = 1
    run = Run(
        id=new_id("run"),
        organization_id=ctx.organization_id,
        agent_id=manager.agent_id,
        agent_version_id=version.id,
        conversation_id=None,
        connection_id=version.spec.get("connection_id"),
        status="running",
        input=body.objective[:2000],
        created_by=ctx.user_id,
        state={},
        started_at=time.time(),
    )
    session.add(run)
    await session.flush()
    mission = Mission(
        id=new_id("mis"),
        organization_id=ctx.organization_id,
        team_id=team.id,
        title=body.title.strip(),
        objective=body.objective.strip(),
        status="planning",
        auto_approve_plan=body.auto_approve_plan,
        limits=limits,
        run_id=run.id,
        conversation_id=body.conversation_id,
        created_by=ctx.user_id,
        state={
            **({"formation": "auto"} if body.formation == "auto" else {}),
            **({"required_checks": [c.strip() for c in body.required_checks]} if body.required_checks else {}),
        },
    )
    session.add(mission)
    await session.flush()
    if body.conversation_id:
        await mission_chat.save_request(session, ctx.organization_id, mission)
    await append_event(
        session,
        organization_id=ctx.organization_id,
        event_type="run.created",
        run_id=run.id,
        agent_id=manager.agent_id,
        source_runtime=SOURCE,
        payload={
            "input_chars": len(body.objective),
            "conversation_id": None,
            "agent_version": version.version,
            "connection_id": run.connection_id,
        },
    )
    await audit(
        session, ctx.organization_id, "mission.create", user_id=ctx.user_id, target_type="mission", target_id=mission.id
    )
    await session.commit()
    repo = Repo(repos_dir / mission.id)
    try:
        await repo.init(f"# {mission.title}\n\n{mission.objective}\n")
    except (GitError, OSError) as exc:
        mission.status, mission.error = "failed", {"code": "REPO_INIT_FAILED", "message": str(exc)[:300]}
        await session.commit()
        return mission
    if import_plan is not None:
        try:
            snapshot = await importer.apply(repo, import_plan, mission.title)
        except (GitError, OSError, importer.ImportRefused) as exc:
            mission.status, mission.error = "failed", {"code": "IMPORT_FAILED", "message": str(exc)[:300]}
            await session.commit()
            return mission
        mission.state = {**(mission.state or {}), "import": {**import_plan.summary(), "snapshot": snapshot}}
    mission.repo_path = str(repo.path)
    await session.commit()
    engine.kick(mission.id)
    return mission


# ------------------------------------------------------------------------------------------ owner actions
async def _run_events(
    session: AsyncSession, m: Mission, org: str, status: str | None, events: list[tuple[str, dict[str, Any]]]
) -> None:
    run = await session.get(Run, m.run_id) if m.run_id else None
    if run is not None and status:
        run.status = status
    for t, payload in events:
        await append_event(
            session, organization_id=org, event_type=t, run_id=m.run_id, source_runtime=SOURCE, payload=payload
        )


async def approve_plan(
    session: AsyncSession,
    ctx: AuthContext,
    mission_id: str,
    engine: WorkforceEngine,
    acknowledge_excluded: bool = False,
) -> Mission:
    require(ctx, "missions:write")
    m = await _mission(session, ctx, mission_id)
    if m.status != "awaiting_plan_approval":
        raise AppError("not_awaiting_plan", "This mission is not waiting for a plan approval.", 409)
    left_out = ((m.state or {}).get("import") or {}).get("excluded") or []
    if left_out and not acknowledge_excluded:
        raise AppError(
            "excluded_not_acknowledged",
            f"{len(left_out)} file(s) of the imported project were not sent to the team (secrets, keys, databases, "
            "binaries, dependencies). Read the list, then approve with acknowledge_excluded.",
            409,
        )
    waiting = await readiness.not_ready(engine.d, ctx.organization_id, m.team_id)
    if waiting:
        raise AppError(
            "profiles_not_ready",
            "These browser profiles are not ready: " + "; ".join(waiting) + ". Sign in or open them, then approve.",
            409,
        )
    m.status, m.pause_reason = "running", None
    await _run_events(
        session,
        m,
        ctx.organization_id,
        "running",
        [("plan.approved", {"mission_id": m.id, "auto": False, "revision": m.plan_revision})],
    )
    await audit(
        session, ctx.organization_id, "plan.approve", user_id=ctx.user_id, target_type="mission", target_id=m.id
    )
    await session.commit()
    engine.kick(m.id)
    return m


async def reject_plan(
    session: AsyncSession, ctx: AuthContext, mission_id: str, reason: str, engine: WorkforceEngine
) -> Mission:
    require(ctx, "missions:write")
    m = await _mission(session, ctx, mission_id)
    if m.status != "awaiting_plan_approval":
        raise AppError("not_awaiting_plan", "This mission is not waiting for a plan approval.", 409)
    reason = reason.strip()[:1000] or "The owner rejected the plan."
    replanned = (m.state or {}).get("replanned")
    if not (isinstance(replanned, dict) and replanned.get("revision") == m.plan_revision):
        replanned = None
    latest = m.plan_revision - 1
    ids = [
        t.id
        for t in (
            await session.execute(
                select(Task).where(Task.mission_id == m.id, Task.generation == latest, Task.status == "pending")
            )
        ).scalars()
    ]
    waiting: set[str] = set()
    if ids and replanned:
        # Tasks that waited for the failed task were moved onto its replacements. Removing the replacements would
        # drop that edge with them, and those tasks would run at once: they go back to waiting for the failed task
        # (whose own replacement is planned again below).
        waiting = set(
            (
                await session.execute(
                    select(TaskDependency.task_id).where(
                        TaskDependency.depends_on_task_id.in_(ids), TaskDependency.task_id.not_in(ids)
                    )
                )
            ).scalars()
        )
    if ids:
        await session.execute(delete(TaskDependency).where(TaskDependency.task_id.in_(ids)))
        await session.execute(delete(TaskDependency).where(TaskDependency.depends_on_task_id.in_(ids)))
        await session.execute(delete(Task).where(Task.id.in_(ids)))
    m.clarifications = [
        *(m.clarifications or []),
        {
            "question": "The owner rejected the previous plan",
            "answer": reason,
            **({"rejected_plan": "yes"} if replanned else {}),
        },
    ]
    m.status = "planning"
    if replanned:
        failed_id = str(replanned["task_id"])
        for task_id in sorted(waiting):
            session.add(
                TaskDependency(task_id=task_id, depends_on_task_id=failed_id, organization_id=ctx.organization_id)
            )
        failed = await session.get(Task, failed_id)
        if failed is not None and failed.status == "replaced":
            failed.status = "failed"
        state = {k: v for k, v in (m.state or {}).items() if k != "replanned"}
        state["replan"] = {"task_id": failed_id, "leader_note": str(replanned.get("leader_note") or "")}
        m.state = state
    await _run_events(
        session, m, ctx.organization_id, "running", [("plan.rejected", {"mission_id": m.id, "reason": reason})]
    )
    await audit(session, ctx.organization_id, "plan.reject", user_id=ctx.user_id, target_type="mission", target_id=m.id)
    await session.commit()
    engine.kick(m.id)
    return m


async def answer_clarification(
    session: AsyncSession, ctx: AuthContext, mission_id: str, answer: str, engine: WorkforceEngine
) -> Mission:
    require(ctx, "missions:write")
    m = await _mission(session, ctx, mission_id)
    if m.status != "awaiting_clarification":
        raise AppError("not_awaiting_clarification", "This mission is not asking a question.", 409)
    text = answer.strip()
    if not text or len(text) > 2000:
        raise AppError("invalid_answer", "Write an answer (up to 2000 characters).", 422)
    m.clarifications = [*(m.clarifications or []), {"question": m.clarification or "", "answer": text}]
    m.clarification, m.status = None, "planning"
    await _run_events(session, m, ctx.organization_id, "running", [("run.resumed", {"resend": False})])
    await session.commit()
    engine.kick(m.id)
    return m


async def pause_mission(session: AsyncSession, ctx: AuthContext, mission_id: str, engine: WorkforceEngine) -> Mission:
    require(ctx, "missions:write")
    m = await _mission(session, ctx, mission_id)
    if m.status not in ("running", "running_with_blocked_tasks", "recovering", "planning"):
        raise AppError("cannot_pause", "Only a running mission can be paused.", 409)
    m.status, m.pause_reason = "paused", "owner"
    await _run_events(session, m, ctx.organization_id, "paused", [("run.paused", {"reason": "owner"})])
    await session.commit()
    engine.hold(mission_id)
    return m


async def resume_mission(session: AsyncSession, ctx: AuthContext, mission_id: str, engine: WorkforceEngine) -> Mission:
    require(ctx, "missions:write")
    m = await _mission(session, ctx, mission_id)
    if m.status != "paused":
        raise AppError("not_paused", "This mission is not paused.", 409)
    if await engaged(session, ctx.organization_id):
        raise AppError("emergency_stop_engaged", "The emergency stop is engaged. Clear it first.", 423)
    has_tasks = (
        await session.execute(select(func.count()).select_from(Task).where(Task.mission_id == m.id))
    ).scalar_one() > 0
    if m.pause_reason == "integration_failed":  # the owner decided to go on: the integration count starts again
        m.state = {k: v for k, v in (m.state or {}).items() if k not in ("integration_replans", "integration_failure")}
    replanning = bool((m.state or {}).get("replan"))  # stopped while the failed part was being planned again
    m.status, m.pause_reason = ("running" if has_tasks and m.plan_revision and not replanning else "planning"), None
    await _run_events(session, m, ctx.organization_id, "running", [("run.resumed", {"resend": False})])
    await session.commit()
    engine.hold(m.id, False)  # paused and resumed before the engine looked: the session goes on
    engine.kick(m.id)
    return m


async def cancel_mission(session: AsyncSession, ctx: AuthContext, mission_id: str, engine: WorkforceEngine) -> Mission:
    require(ctx, "missions:write")
    m = await _mission(session, ctx, mission_id)
    if m.status in TERMINAL:
        raise AppError("mission_finished", "This mission already finished.", 409)
    await audit(
        session, ctx.organization_id, "mission.cancel", user_id=ctx.user_id, target_type="mission", target_id=m.id
    )
    await session.commit()
    if engine.is_live(m.id):
        await engine.cancel(m.id)
    else:
        engine._cancel_requested.add(m.id)
        ectx = await engine._load(m.id)
        await engine._finish_cancel(ectx)
        engine._cancel_requested.discard(m.id)
    await session.refresh(m)
    return m


async def _refuse_while_unresolved(session: AsyncSession, task: Task) -> None:
    """A restart gives the task's model calls a new identity, which would resend a message that may already have
    arrived. So the owner must first say what happened to every operation of this task that is still in doubt."""
    doubtful = (
        (
            await session.execute(
                select(ExternalOperation.id).where(
                    ExternalOperation.organization_id == task.organization_id,
                    ExternalOperation.task_id == task.id,
                    ExternalOperation.status.in_(("started", "unknown")),
                )
            )
        )
        .scalars()
        .all()
    )
    if doubtful:
        raise AppError(
            "unresolved_operations",
            f"{len(doubtful)} operation(s) of this task may already have happened. Resolve them first "
            "(confirm done, confirm not done, or authorise a replay), then restart the task.",
            409,
        )


async def retry_task(
    session: AsyncSession, ctx: AuthContext, mission_id: str, task_id: str, engine: WorkforceEngine
) -> Task:
    require(ctx, "missions:write")
    m = await _mission(session, ctx, mission_id)
    t = await session.get(Task, task_id)
    if t is None or t.mission_id != m.id:
        raise NotFound("Task")
    if t.status not in ("failed", "cancelled"):
        raise AppError("cannot_retry", "Only a failed or cancelled task can be retried.", 409)
    await _refuse_while_unresolved(session, t)
    t.status, t.attempts, t.error, t.excluded_agents, t.finished_at = "pending", 0, None, [], None
    t.restarts += 1  # the model calls of the new run are a new identity, never the old attempt's
    if m.status == "failed":
        m.status, m.error, m.finished_at = "running", None, None
        await _run_events(session, m, ctx.organization_id, "running", [("run.resumed", {"resend": False})])
    await session.commit()
    if m.status == "running":
        engine.kick(m.id)
    return t


async def reassign_task(
    session: AsyncSession, ctx: AuthContext, mission_id: str, task_id: str, agent_id: str, engine: WorkforceEngine
) -> Task:
    require(ctx, "missions:write")
    m = await _mission(session, ctx, mission_id)
    t = await session.get(Task, task_id)
    if t is None or t.mission_id != m.id:
        raise NotFound("Task")
    if t.status not in ("pending", "failed"):
        raise AppError("cannot_reassign", "Only a waiting or failed task can be reassigned.", 409)
    member = (
        await session.execute(
            select(TeamMember).where(TeamMember.team_id == m.team_id, TeamMember.agent_id == agent_id)
        )
    ).scalar_one_or_none()
    if member is None or member.role in ("manager", "reviewer", "leader"):
        raise AppError("not_a_worker", "Choose a worker from this mission's team.", 422)
    t.assigned_agent_id, t.excluded_agents = agent_id, [a for a in (t.excluded_agents or []) if a != agent_id]
    if t.status == "failed":
        await _refuse_while_unresolved(session, t)
        t.status, t.attempts, t.error, t.finished_at = "pending", 0, None, None
        t.restarts += 1
        if m.status == "failed":
            m.status, m.error, m.finished_at = "running", None, None
            await _run_events(session, m, ctx.organization_id, "running", [("run.resumed", {"resend": False})])
    await session.commit()
    if m.status == "running":
        engine.kick(m.id)
    return t


# ------------------------------------------------------------------------------------------ emergency stop
async def set_emergency(
    session: AsyncSession, ctx: AuthContext, engage: bool, reason: str, engine: WorkforceEngine, native_cancel: Any
) -> bool:
    require(ctx, "system:emergency_stop")
    org = await session.get(Organization, ctx.organization_id)
    assert org is not None
    org.settings = {**(org.settings or {}), "emergency_stop": engage}
    await append_event(
        session,
        organization_id=ctx.organization_id,
        event_type="emergency_stop.engaged" if engage else "emergency_stop.cleared",
        payload={"reason": reason[:300]} if engage else {},
        source_runtime=SOURCE,
    )
    await audit(
        session,
        ctx.organization_id,
        "emergency_stop.engage" if engage else "emergency_stop.clear",
        user_id=ctx.user_id,
        details={"reason": reason[:300]},
    )
    await session.commit()
    if engage:
        engine.stop_all(ctx.organization_id)
        await native_cancel(ctx.organization_id)
    return engage


async def stop_agent(
    session: AsyncSession, ctx: AuthContext, agent_id: str, engine: WorkforceEngine, native_cancel_agent: Any
) -> dict[str, int]:
    require(ctx, "runs:cancel")
    a = await session.get(Agent, agent_id)
    if a is None or a.organization_id != ctx.organization_id or a.deleted_at is not None:
        raise NotFound("Agent")
    await audit(
        session,
        ctx.organization_id,
        "agent.stop",
        user_id=ctx.user_id,
        agent_id=agent_id,
        target_type="agent",
        target_id=agent_id,
    )
    await session.commit()
    return {"tasks": engine.stop_agent(agent_id), "runs": await native_cancel_agent(agent_id)}


# ------------------------------------------------------------------------------------------ queries
async def list_missions(session: AsyncSession, ctx: AuthContext, conversation_id: str | None = None) -> list[Mission]:
    require(ctx, "missions:read")
    query = select(Mission).where(Mission.organization_id == ctx.organization_id)
    if conversation_id:
        query = query.where(Mission.conversation_id == conversation_id)
    rows = await session.execute(query.order_by(Mission.created_at.desc()).limit(100))
    return list(rows.scalars())


async def mission_detail(session: AsyncSession, ctx: AuthContext, mission_id: str) -> dict[str, Any]:
    require(ctx, "missions:read")
    m = await _mission(session, ctx, mission_id)
    tasks = list((await session.execute(select(Task).where(Task.mission_id == m.id).order_by(Task.position))).scalars())
    deps: dict[str, list[str]] = {}
    for d in (
        (
            await session.execute(select(TaskDependency).where(TaskDependency.task_id.in_([t.id for t in tasks])))
        ).scalars()
        if tasks
        else []
    ):
        deps.setdefault(d.task_id, []).append(d.depends_on_task_id)
    by_id = {t.id: t for t in tasks}
    prs = list(
        (
            await session.execute(
                select(PullRequest).where(PullRequest.mission_id == m.id).order_by(PullRequest.number)
            )
        ).scalars()
    )
    team = await session.get(Team, m.team_id)
    recoveries = (
        await session.execute(
            select(OperationRecovery).where(OperationRecovery.mission_id == m.id).order_by(OperationRecovery.created_at)
        )
    ).scalars()
    return {
        "recovery": [recovery.view(r) for r in recoveries],
        "mission": mission_view(m),
        "team": {"id": team.id, "name": team.name, "pattern": team.pattern} if team else None,
        "tasks": [
            task_view(t, deps.get(t.id, []), task_state(t, [by_id[x].status for x in deps.get(t.id, []) if x in by_id]))
            for t in tasks
        ],
        "pull_requests": [pr_view(p) for p in prs],
        "schedule": await _schedule(session, m, tasks, deps),
    }


async def _schedule(
    session: AsyncSession, m: Mission, tasks: list[Task], deps: dict[str, list[str]]
) -> dict[str, Any] | None:
    """What will run together and what waits, for a plan that is waiting for approval or already running."""
    if not tasks:
        return None
    team = await session.get(Team, m.team_id)
    members = (await session.execute(select(TeamMember).where(TeamMember.team_id == m.team_id))).scalars().all()
    workers = sum(1 for x in members if x.role not in ("manager", "reviewer", "leader"))
    by_id = {t.id: t.key for t in tasks}
    keyed = {by_id[t.id]: [by_id[d] for d in deps.get(t.id, []) if d in by_id] for t in tasks}
    limits = m.limits or {}
    return schedule.preview(
        [(t.key, t.title) for t in tasks],
        keyed,
        sequential=bool(limits.get("sequential")) or (team is not None and team.pattern == "sequential"),
        max_concurrency=int(limits.get("max_concurrency", capacity.MAX_PARALLEL)),
        workers=max(1, workers),
        safe=capacity.safe_concurrency(),
    )


async def list_prs(
    session: AsyncSession, ctx: AuthContext, mission_id: str | None = None, status: str | None = None
) -> list[PullRequest]:
    require(ctx, "missions:read")
    stmt = select(PullRequest).where(PullRequest.organization_id == ctx.organization_id)
    if mission_id:
        stmt = stmt.where(PullRequest.mission_id == mission_id)
    if status:
        stmt = stmt.where(PullRequest.status == status)
    return list((await session.execute(stmt.order_by(PullRequest.created_at.desc()).limit(200))).scalars())


async def pr_detail(session: AsyncSession, ctx: AuthContext, pr_id: str, repos_dir: Any) -> dict[str, Any]:
    require(ctx, "missions:read")
    p = await session.get(PullRequest, pr_id)
    if p is None or p.organization_id != ctx.organization_id:
        raise NotFound("Pull request")
    reviews = list(
        (await session.execute(select(Review).where(Review.pr_id == p.id).order_by(Review.created_at))).scalars()
    )
    repo = Repo(repos_dir / p.mission_id)
    try:
        diff = await repo.merge_diff(p.merge_commit) if p.merge_commit else await repo.diff(p.branch)
    except GitError:
        diff = ""
    return {
        "pull_request": pr_view(p),
        "diff": diff,
        "reviews": [
            {
                "id": r.id,
                "reviewer_agent_id": r.reviewer_agent_id,
                "verdict": r.verdict,
                "summary": r.summary,
                "comments": r.comments,
                "round": r.round,
                "created_at": r.created_at,
            }
            for r in reviews
        ],
    }


# ---------------------------------------------------------------- the mission's deliverable
DELIVERABLE_REF = "main"  # only merged work: a worker's branch is never part of the deliverable
MAX_VIEW_BYTES = 1_000_000  # larger files are downloaded with the archive, not shown inline


async def mission_files(session: AsyncSession, ctx: AuthContext, mission_id: str, repos_dir: Any) -> dict[str, Any]:
    """The files on the mission repository's main branch (what was merged), with sizes."""
    require(ctx, "missions:read")
    m = await _mission(session, ctx, mission_id)
    repo = Repo(repos_dir / m.id)
    try:
        tree = await repo.tree(DELIVERABLE_REF)
        head = await repo.head(DELIVERABLE_REF) if tree else None
    except GitError:
        tree, head = [], None
    merged = (
        await session.execute(
            select(func.count())
            .select_from(PullRequest)
            .where(PullRequest.mission_id == m.id, PullRequest.status == "merged")
        )
    ).scalar_one()
    return {
        "mission_id": m.id,
        "ref": DELIVERABLE_REF,
        "commit": head,
        "merged_changes": int(merged),
        "files": [{"path": p, "size": size} for p, size in tree],
    }


async def mission_file(
    session: AsyncSession, ctx: AuthContext, mission_id: str, path: str, repos_dir: Any
) -> dict[str, Any]:
    """One merged file. Only a path that is on the main branch can be read (no path outside the repository)."""
    require(ctx, "missions:read")
    m = await _mission(session, ctx, mission_id)
    try:
        clean = safe_path(path)
    except UnsafePath as exc:
        raise AppError("unsafe_path", "That is not a file of this mission.", 400) from exc
    repo = Repo(repos_dir / m.id)
    try:
        sizes = dict(await repo.tree(DELIVERABLE_REF))
    except GitError:
        sizes = {}
    if clean not in sizes:
        raise NotFound("File")
    size = sizes[clean]
    if size > MAX_VIEW_BYTES:
        return {"path": clean, "size": size, "text": False, "too_large": True, "content": None}
    text = await repo.read_text(clean, DELIVERABLE_REF)
    return {"path": clean, "size": size, "text": text is not None, "too_large": False, "content": text}


async def mission_archive(session: AsyncSession, ctx: AuthContext, mission_id: str, repos_dir: Any) -> bytes:
    """The merged files as one ZIP archive (git archive of the main branch)."""
    require(ctx, "missions:read")
    m = await _mission(session, ctx, mission_id)
    repo = Repo(repos_dir / m.id)
    try:
        if not await repo.tree(DELIVERABLE_REF):
            raise NotFound("Deliverable")
        return await repo.archive_zip(DELIVERABLE_REF)
    except GitError as exc:
        raise NotFound("Deliverable") from exc


async def export_mission(session: AsyncSession, ctx: AuthContext, mission_id: str) -> dict[str, str]:
    """Write a finished mission's result back as a NEW branch (or folder) of the imported project. Never pushes."""
    require(ctx, "missions:write")
    m = await _mission(session, ctx, mission_id)
    if m.status != "completed" or not m.repo_path:
        raise AppError("not_completed", "Only a completed mission can be exported.", 409)
    try:
        out = await importer.export(Repo(Path(m.repo_path)), m.state or {}, m.title)
    except importer.ImportRefused as exc:
        raise AppError(exc.code, exc.message, 409) from exc
    except GitError as exc:
        raise AppError("export_failed", str(exc)[:300], 500) from exc
    m.state = {**(m.state or {}), "exported": out}
    await audit(
        session, ctx.organization_id, "mission.export", user_id=ctx.user_id, target_type="mission", target_id=m.id
    )
    await session.commit()
    return out
