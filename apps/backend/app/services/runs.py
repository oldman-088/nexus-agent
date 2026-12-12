"""Run queries, cancel/resume, dashboard counts."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import AuthContext, require
from app.db.models import Agent, Approval, AuditLog, Event, Mission, ProviderConnection, PullRequest, Run
from app.events.store import events_after, to_wire

from .errors import AppError, NotFound


async def get_run(session: AsyncSession, ctx: AuthContext, run_id: str) -> Run:
    require(ctx, "runs:read")
    run = await session.get(Run, run_id)
    if run is None or run.organization_id != ctx.organization_id:
        raise NotFound("Run")
    return run


async def list_runs(
    session: AsyncSession,
    ctx: AuthContext,
    *,
    agent_id: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Run]:
    require(ctx, "runs:read")
    stmt = select(Run).where(Run.organization_id == ctx.organization_id)
    if agent_id:
        stmt = stmt.where(Run.agent_id == agent_id)
    if status:
        stmt = stmt.where(Run.status == status)
    rows = await session.execute(
        stmt.order_by(Run.created_at.desc()).limit(max(1, min(limit, 200))).offset(max(0, offset))
    )
    return list(rows.scalars())


async def run_events(
    session: AsyncSession, ctx: AuthContext, run_id: str, after: int = 0, limit: int = 1000
) -> list[dict[str, Any]]:
    await get_run(session, ctx, run_id)
    return [to_wire(e) for e in await events_after(session, ctx.organization_id, after, run_id, limit)]


def run_view(run: Run) -> dict[str, Any]:
    return {
        "id": run.id,
        "agent_id": run.agent_id,
        "agent_version_id": run.agent_version_id,
        "conversation_id": run.conversation_id,
        "connection_id": run.connection_id,
        "status": run.status,
        "input": run.input,
        "output": run.output,
        "error": run.error,
        "step": int((run.state or {}).get("step", 0)),
        "pending": (run.state or {}).get("pending"),
        "created_at": run.created_at,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
    }


async def dashboard(session: AsyncSession, ctx: AuthContext) -> dict[str, Any]:
    """Real counts only."""
    require(ctx, "runs:read")
    org = ctx.organization_id

    async def count(stmt: Any) -> int:
        return int((await session.execute(stmt)).scalar_one())

    status_rows = (
        await session.execute(select(Run.status, func.count()).where(Run.organization_id == org).group_by(Run.status))
    ).all()
    mission_rows = (
        await session.execute(
            select(Mission.status, func.count()).where(Mission.organization_id == org).group_by(Mission.status)
        )
    ).all()
    return {
        "agents": await count(
            select(func.count()).select_from(Agent).where(Agent.organization_id == org, Agent.deleted_at.is_(None))
        ),
        "agents_enabled": await count(
            select(func.count())
            .select_from(Agent)
            .where(Agent.organization_id == org, Agent.deleted_at.is_(None), Agent.enabled.is_(True))
        ),
        "connections": await count(
            select(func.count()).select_from(ProviderConnection).where(ProviderConnection.organization_id == org)
        ),
        "runs_total": sum(n for _s, n in status_rows),
        "runs_by_status": {s: n for s, n in status_rows},
        "pending_approvals": await count(
            select(func.count())
            .select_from(Approval)
            .where(Approval.organization_id == org, Approval.status == "pending")
        ),
        "events": await count(select(func.count()).select_from(Event).where(Event.organization_id == org)),
        "missions_total": sum(n for _s, n in mission_rows),
        "missions_by_status": {s: n for s, n in mission_rows},
        "pull_requests_open": await count(
            select(func.count())
            .select_from(PullRequest)
            .where(
                PullRequest.organization_id == org, PullRequest.status.in_(("open", "approved", "changes_requested"))
            )
        ),
        "pull_requests_merged": await count(
            select(func.count())
            .select_from(PullRequest)
            .where(PullRequest.organization_id == org, PullRequest.status == "merged")
        ),
    }


async def list_approvals(session: AsyncSession, ctx: AuthContext, status: str | None = "pending") -> list[Approval]:
    require(ctx, "runs:read")
    stmt = select(Approval).where(Approval.organization_id == ctx.organization_id)
    if status:
        stmt = stmt.where(Approval.status == status)
    return list((await session.execute(stmt.order_by(Approval.requested_at.desc()).limit(200))).scalars())


async def list_audit(
    session: AsyncSession, ctx: AuthContext, limit: int = 100, before: str | None = None
) -> list[AuditLog]:
    require(ctx, "audit:read")
    query = select(AuditLog).where(AuditLog.organization_id == ctx.organization_id)
    if before is not None:
        last = await session.get(AuditLog, before)
        if last is None or last.organization_id != ctx.organization_id:
            raise AppError("not_found", "No such audit entry.", 404)
        # several entries may share a time: the id settles the order, so none is skipped or shown twice
        query = query.where(tuple_(AuditLog.created_at, AuditLog.id) < (last.created_at, last.id))
    rows = await session.execute(query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(max(1, limit)))
    return list(rows.scalars())


def ensure_cancellable(run: Run) -> None:
    if run.status in ("completed", "failed", "cancelled"):
        raise AppError("run_finished", "This run already finished.", 409)
