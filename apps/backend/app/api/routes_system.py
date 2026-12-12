from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.core.rbac import AuthContext
from app.db.models import Event, Tool
from app.events.store import events_after, to_wire
from app.mcp.service import tools_for
from app.runtimes.adapters import autogen
from app.services import auth as auth_service
from app.services import external_ops as ext_ops
from app.services import runs as runs_svc
from app.services.errors import AppError

from .deps import Ctx, Session

router = APIRouter(tags=["system"])

WS_AUTH_TIMEOUT_S = 10
REPLAY_PAGE = 500


@router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    """Public, no secrets: used by the startup check and the desktop shell."""
    c = request.app.state.c
    db_ok = True
    try:
        async with c.db.session() as s:
            await s.execute(select(1))
    except Exception:
        db_ok = False
    return {
        "status": "ok" if db_ok else "degraded",
        "version": "0.2.0",
        "database": db_ok,
        "workers": c.pool.alive(),
        "bridge": await c.bridge.healthy(),
    }


@router.get("/dashboard")
async def dashboard(ctx: Ctx, session: Session) -> dict[str, Any]:
    return await runs_svc.dashboard(session, ctx)


@router.get("/system/runtimes")
async def runtimes(ctx: Ctx, request: Request) -> dict[str, Any]:
    native = await request.app.state.c.runtime.capabilities()
    return {
        "runtimes": [
            {"name": "native", "installed": True, "capabilities": native.model_dump()},
            {"name": "autogen", "installed": autogen.installed(), "capabilities": autogen.CAPABILITIES.model_dump()},
        ]
    }


@router.get("/tools")
async def tools(ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    rows: list[Any] = list((await session.execute(select(Tool).order_by(Tool.name))).scalars())
    rows += (await tools_for(session, request.app.state.c.db, ctx.organization_id)).values()
    return {
        "tools": [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.input_schema,
                "requires_approval": t.requires_approval,
                "risk": t.risk,
            }
            for t in rows
        ]
    }


class ResolveBody(BaseModel):
    outcome: str  # succeeded | failed | replay
    note: str = Field(default="", max_length=500)
    result: str | None = Field(default=None, max_length=60_000)  # the model's answer, if the owner has it
    confirm_replay: bool = False


@router.get("/external-operations")
async def external_operations(
    ctx: Ctx,
    session: Session,
    status: str | None = None,
    mission_id: str | None = None,
    run_id: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    rows = await ext_ops.list_operations(session, ctx, status=status, mission_id=mission_id, run_id=run_id, limit=limit)
    return {"operations": [ext_ops.view(r) for r in rows]}


@router.post("/external-operations/{op_id}/resolve")
async def resolve_external_operation(op_id: str, body: ResolveBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    return ext_ops.view(
        await ext_ops.resolve(
            session, ctx, op_id, body.outcome, body.note, result=body.result, confirm_replay=body.confirm_replay
        )
    )


@router.get("/audit")
async def audit_log(ctx: Ctx, session: Session, limit: int = 100, before: str | None = None) -> dict[str, Any]:
    """Newest first. ``next`` is what to pass as ``before`` for the older ones (null: nothing is older)."""
    size = max(1, min(limit, 500))
    rows = await runs_svc.list_audit(session, ctx, size + 1, before)
    older, rows = len(rows) > size, rows[:size]
    return {
        "next": rows[-1].id if older else None,
        "entries": [
            {
                "id": a.id,
                "action": a.action,
                "target_type": a.target_type,
                "target_id": a.target_id,
                "actor_user_id": a.actor_user_id,
                "actor_agent_id": a.actor_agent_id,
                "details": a.details,
                "created_at": a.created_at,
            }
            for a in rows
        ],
    }


@router.websocket("/events/ws")
async def events_ws(ws: WebSocket) -> None:
    """Live events with resume. Client sends {"type":"auth","token"}, then {"type":"subscribe","after":<last seq>}."""
    c = ws.app.state.c
    origin = ws.headers.get("origin")
    if origin is not None and origin not in c.settings.app_origins:
        await ws.close(code=4403)
        return
    await ws.accept()
    try:
        first = await asyncio.wait_for(ws.receive_json(), WS_AUTH_TIMEOUT_S)
        if first.get("type") != "auth":
            await ws.close(code=4400)
            return
        async with c.db.session() as s:
            try:
                ctx: AuthContext = await auth_service.authenticate(s, str(first.get("token", "")))
            except AppError:
                await ws.close(code=4401)
                return
        sub = await asyncio.wait_for(ws.receive_json(), WS_AUTH_TIMEOUT_S)
        if sub.get("type") != "subscribe":
            await ws.close(code=4400)
            return
        after = int(sub.get("after") or 0)
        run_filter = sub.get("run_id")
        if after < 0:  # "from now": a fresh page loads its state over REST and only needs what happens next
            async with c.db.session() as s:
                after = int(
                    (
                        await s.execute(
                            select(func.coalesce(func.max(Event.id), 0)).where(
                                Event.organization_id == ctx.organization_id
                            )
                        )
                    ).scalar_one()
                )
        async with c.bus.subscribe(ctx.organization_id) as queue:
            # Subscribe first, then replay from the database, so nothing between the two is lost; dedupe by seq.
            last = after
            while True:
                async with c.db.session() as s:
                    batch = await events_after(s, ctx.organization_id, last, run_filter, REPLAY_PAGE)
                for ev in batch:
                    await ws.send_json({"type": "event", "event": to_wire(ev)})
                    last = ev.id
                if len(batch) < REPLAY_PAGE:
                    break
            await ws.send_json({"type": "ready", "last_seq": last})

            async def pump() -> None:
                nonlocal last
                while True:
                    wire = await queue.get()
                    if wire is None:
                        continue
                    if wire.get("event_type") == "stream.overflow":
                        await ws.send_json({"type": "resync", "last_seq": last})
                        continue
                    if run_filter and wire.get("run_id") != run_filter:
                        continue
                    seq = wire.get("seq")
                    if seq is not None:
                        if seq <= last:
                            continue
                        last = seq
                    await ws.send_json({"type": "event", "event": wire})

            pump_task = asyncio.create_task(pump())
            try:
                while True:
                    msg = await ws.receive_json()  # keeps the socket open and notices disconnects
                    if msg.get("type") == "ping":
                        await ws.send_json({"type": "pong"})
            finally:
                pump_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await pump_task
    except (WebSocketDisconnect, TimeoutError, RuntimeError):
        return
