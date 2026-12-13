from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.rbac import require
from app.db.models import Approval, Run, WorkflowRun
from app.events.store import append_event
from app.runtimes.base import UnsupportedOperation
from app.services import approvals as approvals_svc
from app.services import chat as chat_svc
from app.services import delegation
from app.services import missions as missions_svc
from app.services import policies as policies_svc
from app.services import quality as quality_svc
from app.services import runs as runs_svc
from app.services.errors import AppError
from app.services.missions import engaged as emergency_engaged

from .deps import Ctx, Session

router = APIRouter(tags=["chat"])


def _conv_view(c: Any) -> dict[str, Any]:
    return {
        "id": c.id,
        "agent_id": c.agent_id,
        "title": c.title,
        "settings": {"auto_delegate": bool((c.settings or {}).get("auto_delegate"))},
        "created_at": c.created_at,
        "updated_at": c.updated_at,
        "deleted_at": c.deleted_at,
    }


def _msg_view(m: Any) -> dict[str, Any]:
    return {
        "id": m.id,
        "role": m.role,
        "content": m.content,
        "run_id": m.run_id,
        "created_at": m.created_at,
        "meta": m.meta,
    }


def _approval_view(a: Approval) -> dict[str, Any]:
    return {
        "id": a.id,
        "run_id": a.run_id,
        "agent_id": a.agent_id,
        "tool": a.tool_name,
        "input": a.tool_input,
        "status": a.status,
        "requested_at": a.requested_at,
        "decided_at": a.decided_at,
        "reason": a.reason,
    }


class ConversationBody(BaseModel):
    agent_id: str
    title: str = Field(default="", max_length=200)


class MessageBody(BaseModel):
    text: str = Field(max_length=60_000)


class DecisionBody(BaseModel):
    reason: str = Field(default="", max_length=500)


class ResumeBody(BaseModel):
    resend: bool = False
    recover: bool = False  # read the answer from the agent's page instead of sending the prompt again


@router.post("/conversations", status_code=201)
async def create_conversation(body: ConversationBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    return _conv_view(await chat_svc.create_conversation(session, ctx, body.agent_id, body.title))


@router.get("/conversations")
async def list_conversations(
    ctx: Ctx, session: Session, agent_id: str | None = None, q: str = "", trash: bool = False
) -> dict[str, Any]:
    return {
        "conversations": [
            _conv_view(c) for c in await chat_svc.list_conversations(session, ctx, agent_id=agent_id, q=q, trash=trash)
        ]
    }


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: str, ctx: Ctx, session: Session) -> dict[str, Any]:
    conv, msgs = await chat_svc.get_messages(session, ctx, conversation_id)
    active = (
        (
            await session.execute(
                select(Run)
                .where(
                    Run.conversation_id == conv.id, Run.status.in_(("queued", "running", "waiting_approval", "paused"))
                )
                .order_by(Run.created_at.desc())
            )
        )
        .scalars()
        .first()
    )
    runs = (
        (await session.execute(select(Run).where(Run.conversation_id == conv.id).order_by(Run.created_at)))
        .scalars()
        .all()
    )
    return {
        "conversation": _conv_view(conv),
        "messages": [_msg_view(m) for m in msgs],
        "active_run": runs_svc.run_view(active) if active else None,
        "runs": [runs_svc.run_view(r) for r in runs],
    }


@router.post("/conversations/{conversation_id}/messages", status_code=202)
async def send_message(
    conversation_id: str, body: MessageBody, ctx: Ctx, session: Session, request: Request
) -> dict[str, Any]:
    c = request.app.state.c
    conv = await chat_svc.conversation_of(session, ctx, conversation_id)
    if delegation.enabled(conv) and body.text.strip():
        team = await delegation.manager_team(session, ctx.organization_id, conv.agent_id)
        if team is not None:
            decision = await delegation.decide(c, session, team, conv.agent_id, body.text)
            if decision.kind != "chat":
                mission = await missions_svc.create_mission(
                    session,
                    ctx,
                    missions_svc.MissionBody(
                        team_id=team.id,
                        title=(decision.title or body.text.strip().splitlines()[0])[:200],
                        objective=body.text.strip()[:8000],
                        formation="auto" if decision.kind == "team" else "fixed",
                        conversation_id=conv.id,
                    ),
                    c.workforce,
                    c.repos_dir,
                )
                await delegation.acknowledge(session, conv, decision, mission.id, team)
                await session.commit()
                return {
                    "run": None,
                    "delegation": {"decision": decision.kind, "mission": missions_svc.mission_view(mission)},
                }
    run = await chat_svc.start_run(session, ctx, conversation_id, body.text)
    c.pool.enqueue(run.id, run.organization_id)
    return {"run": runs_svc.run_view(run), "delegation": None}


class SettingsBody(BaseModel):
    auto_delegate: bool


@router.put("/conversations/{conversation_id}/settings")
async def set_settings(conversation_id: str, body: SettingsBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    return _conv_view(await chat_svc.set_conversation_settings(session, ctx, conversation_id, body.auto_delegate))


@router.post("/conversations/{conversation_id}/trash")
async def trash(conversation_id: str, ctx: Ctx, session: Session) -> dict[str, Any]:
    return _conv_view(await chat_svc.trash_conversation(session, ctx, conversation_id, restore=False))


@router.post("/conversations/{conversation_id}/restore")
async def restore(conversation_id: str, ctx: Ctx, session: Session) -> dict[str, Any]:
    return _conv_view(await chat_svc.trash_conversation(session, ctx, conversation_id, restore=True))


@router.get("/conversations/{conversation_id}/export")
async def export(conversation_id: str, ctx: Ctx, session: Session) -> dict[str, Any]:
    return await chat_svc.export_conversation(session, ctx, conversation_id)


@router.get("/runs")
async def list_runs(
    ctx: Ctx, session: Session, agent_id: str | None = None, status: str | None = None, limit: int = 50, offset: int = 0
) -> dict[str, Any]:
    return {
        "runs": [
            runs_svc.run_view(r)
            for r in await runs_svc.list_runs(
                session, ctx, agent_id=agent_id, status=status, limit=limit, offset=offset
            )
        ]
    }


@router.get("/runs/{run_id}")
async def get_run(run_id: str, ctx: Ctx, session: Session) -> dict[str, Any]:
    run = await runs_svc.get_run(session, ctx, run_id)
    approvals = (
        (await session.execute(select(Approval).where(Approval.run_id == run.id).order_by(Approval.requested_at)))
        .scalars()
        .all()
    )
    return {"run": runs_svc.run_view(run), "approvals": [_approval_view(a) for a in approvals]}


@router.get("/runs/{run_id}/events")
async def run_events(run_id: str, ctx: Ctx, session: Session, after: int = 0, limit: int = 1000) -> dict[str, Any]:
    return {"events": await runs_svc.run_events(session, ctx, run_id, after, limit)}


@router.post("/runs/{run_id}/cancel")
async def cancel(run_id: str, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    require(ctx, "runs:cancel")
    c = request.app.state.c
    run = await runs_svc.get_run(session, ctx, run_id)
    runs_svc.ensure_cancellable(run)
    if await session.get(WorkflowRun, run_id) is not None:
        await c.workflows.cancel(run_id)
        return {"cancelling": True}
    live = run_id in c.runtime._tasks
    await c.runtime.cancel(run_id)
    if not live:  # paused/queued: nothing is executing, so record the cancellation here
        run.status = "cancelled"
        import time as _t

        run.finished_at = _t.time()
        await append_event(
            session,
            organization_id=ctx.organization_id,
            event_type="run.cancelled",
            run_id=run.id,
            agent_id=run.agent_id,
            payload={"reason": "cancelled by the owner"},
        )
        await session.commit()
        c.runtime._cancelled.discard(run_id)
    return {"cancelling": True}


@router.post("/runs/{run_id}/resume")
async def resume(run_id: str, body: ResumeBody, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    require(ctx, "chat:use")
    c = request.app.state.c
    run = await runs_svc.get_run(session, ctx, run_id)
    if await session.get(WorkflowRun, run.id) is not None:
        if run.status != "paused":
            raise AppError("cannot_resume", "Only a paused run can be resumed.", 409)
        if await emergency_engaged(session, ctx.organization_id):
            raise AppError("emergency_stop_engaged", "The emergency stop is engaged. Clear it first.", 423)
        run.status = "queued"
        await append_event(
            session,
            organization_id=ctx.organization_id,
            event_type="run.resumed",
            run_id=run.id,
            source_runtime="langgraph",
            payload={"resend": body.resend},
        )
        await session.commit()
        c.workflows.kick(run.id)
        return {"resuming": True}
    try:
        await c.runtime.resume(run.id, {"resend": body.resend, "recover": body.recover})
    except UnsupportedOperation as exc:
        raise AppError("cannot_resume", exc.operation.removeprefix("resume: "), 409) from exc
    c.pool.enqueue(run.id, run.organization_id)
    return {"resuming": True}


class PoliciesBody(BaseModel):
    policies: dict[str, str]


@router.get("/approval-policies")
async def get_approval_policies(ctx: Ctx, session: Session) -> dict[str, Any]:
    """Per category: auto (approved by policy), human (the owner decides, the default) or disabled (never runs)."""
    require(ctx, "runs:read")
    return {
        "policies": await policies_svc.get_policies(session, ctx.organization_id),
        "allowed": {k: list(v) for k, v in policies_svc.ALLOWED.items()},
        "defaults": policies_svc.DEFAULT,
    }


@router.put("/approval-policies")
async def put_approval_policies(body: PoliciesBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    return {"policies": await policies_svc.set_policies(session, ctx, body.policies)}


@router.get("/quality-settings")
async def get_quality_settings(ctx: Ctx, session: Session) -> quality_svc.Quality:
    require(ctx, "runs:read")
    return await quality_svc.get_quality(session, ctx.organization_id)


@router.put("/quality-settings")
async def put_quality_settings(body: quality_svc.Quality, ctx: Ctx, session: Session) -> quality_svc.Quality:
    return await quality_svc.set_quality(session, ctx, body)


@router.get("/approvals")
async def list_approvals(ctx: Ctx, session: Session, status: str | None = "pending") -> dict[str, Any]:
    return {"approvals": [_approval_view(a) for a in await runs_svc.list_approvals(session, ctx, status or None)]}


@router.post("/approvals/{approval_id}/approve")
async def approve(approval_id: str, body: DecisionBody, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    return _approval_view(
        await approvals_svc.decide(
            session, ctx, approval_id, approve=True, reason=body.reason, hub=request.app.state.c.approvals
        )
    )


@router.post("/approvals/{approval_id}/reject")
async def reject(approval_id: str, body: DecisionBody, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    return _approval_view(
        await approvals_svc.decide(
            session, ctx, approval_id, approve=False, reason=body.reason, hub=request.app.state.c.approvals
        )
    )
