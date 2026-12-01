"""Approval hook: runs wait here until the owner (or a permitted member) decides."""

from __future__ import annotations

import asyncio
import contextlib
import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import AuthContext, require
from app.db.base import Database
from app.db.models import Approval
from app.events.store import append_event

from .audit import audit
from .errors import AppError


class ApprovalHub:
    """In-process wake-ups. The database row stays the source of truth (so a restart loses nothing)."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self._events: dict[str, asyncio.Event] = {}

    def _event(self, approval_id: str) -> asyncio.Event:
        return self._events.setdefault(approval_id, asyncio.Event())

    def notify(self, approval_id: str) -> None:
        self._event(approval_id).set()

    async def wait(self, approval_id: str) -> Approval:
        """Block until the approval is decided. Returns the decided row."""
        event = self._event(approval_id)
        try:
            while True:
                async with self.db.session() as s:
                    row = await s.get(Approval, approval_id)
                    if row is None:
                        raise LookupError(approval_id)
                    if row.status != "pending":
                        return row
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(event.wait(), 1.0)
                event.clear()
        finally:
            self._events.pop(approval_id, None)


class ApprovalError(AppError):
    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(code, message, status)


async def decide(
    session: AsyncSession, ctx: AuthContext, approval_id: str, *, approve: bool, reason: str, hub: ApprovalHub
) -> Approval:
    require(ctx, "approvals:decide")
    row = (
        await session.execute(
            select(Approval).where(Approval.id == approval_id, Approval.organization_id == ctx.organization_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise ApprovalError("not_found", "Approval not found.", 404)
    if row.status != "pending":
        raise ApprovalError("already_decided", "This approval was already decided.")
    from app.db.models import Mission, WorkflowRun

    is_mission = (await session.execute(select(Mission.id).where(Mission.run_id == row.run_id))).first() is not None
    source = "software_team" if is_mission else "native"
    if await session.get(WorkflowRun, row.run_id) is not None:
        source = "langgraph"
    row.status = "approved" if approve else "rejected"
    row.decided_by = ctx.user_id
    row.decided_at = time.time()
    row.reason = reason[:500]
    await append_event(
        session,
        organization_id=ctx.organization_id,
        run_id=row.run_id,
        agent_id=row.agent_id,
        event_type="approval.approved" if approve else "approval.rejected",
        payload={"approval_id": row.id, "tool": row.tool_name, "reason": row.reason},
        source_runtime=source,
    )
    await audit(
        session,
        ctx.organization_id,
        "approval.approved" if approve else "approval.rejected",
        user_id=ctx.user_id,
        agent_id=row.agent_id,
        target_type="approval",
        target_id=row.id,
        details={"tool": row.tool_name},
    )
    await session.commit()
    hub.notify(row.id)
    return row
