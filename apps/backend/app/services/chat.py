"""Conversations, messages and starting runs."""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.core.rbac import AuthContext, require
from app.db.models import Agent, AgentVersion, Conversation, Message, ProviderConnection, Run
from app.events.store import append_event

from .audit import audit
from .errors import AppError, NotFound


async def _conv(
    session: AsyncSession, ctx: AuthContext, conversation_id: str, *, deleted: bool = False
) -> Conversation:
    conv = await session.get(Conversation, conversation_id)
    if (
        conv is None
        or conv.organization_id != ctx.organization_id
        or ((conv.deleted_at is not None) != deleted and not (deleted and conv.deleted_at is None))
    ):
        raise NotFound("Conversation")
    return conv


async def create_conversation(session: AsyncSession, ctx: AuthContext, agent_id: str, title: str = "") -> Conversation:
    require(ctx, "chat:use")
    agent = await session.get(Agent, agent_id)
    if agent is None or agent.organization_id != ctx.organization_id or agent.deleted_at is not None:
        raise NotFound("Agent")
    conv = Conversation(
        id=new_id("conv"),
        organization_id=ctx.organization_id,
        agent_id=agent_id,
        title=title.strip()[:200],
        created_by=ctx.user_id,
    )
    session.add(conv)
    await session.commit()
    return conv


async def conversation_of(session: AsyncSession, ctx: AuthContext, conversation_id: str) -> Conversation:
    require(ctx, "chat:use")
    return await _conv(session, ctx, conversation_id)


async def set_conversation_settings(
    session: AsyncSession, ctx: AuthContext, conversation_id: str, auto_delegate: bool
) -> Conversation:
    require(ctx, "chat:use")
    conv = await _conv(session, ctx, conversation_id)
    conv.settings = {**(conv.settings or {}), "auto_delegate": auto_delegate}
    await session.commit()
    return conv


async def list_conversations(
    session: AsyncSession, ctx: AuthContext, *, agent_id: str | None = None, q: str = "", trash: bool = False
) -> list[Conversation]:
    require(ctx, "runs:read")
    stmt = select(Conversation).where(Conversation.organization_id == ctx.organization_id)
    stmt = stmt.where(Conversation.deleted_at.is_not(None) if trash else Conversation.deleted_at.is_(None))
    if agent_id:
        stmt = stmt.where(Conversation.agent_id == agent_id)
    if q.strip():
        like = f"%{q.strip()}%"
        in_messages = select(Message.conversation_id).where(
            Message.organization_id == ctx.organization_id, Message.content.ilike(like)
        )
        stmt = stmt.where(or_(Conversation.title.ilike(like), Conversation.id.in_(in_messages)))
    rows = await session.execute(stmt.order_by(Conversation.updated_at.desc()).limit(200))
    return list(rows.scalars())


async def get_messages(
    session: AsyncSession, ctx: AuthContext, conversation_id: str
) -> tuple[Conversation, list[Message]]:
    require(ctx, "runs:read")
    conv = await session.get(Conversation, conversation_id)
    if conv is None or conv.organization_id != ctx.organization_id:
        raise NotFound("Conversation")
    rows = await session.execute(
        select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at, Message.id)
    )
    return conv, list(rows.scalars())


async def trash_conversation(
    session: AsyncSession, ctx: AuthContext, conversation_id: str, *, restore: bool
) -> Conversation:
    require(ctx, "chat:use")
    conv = await session.get(Conversation, conversation_id)
    if conv is None or conv.organization_id != ctx.organization_id:
        raise NotFound("Conversation")
    conv.deleted_at = None if restore else time.time()
    await audit(
        session,
        ctx.organization_id,
        "conversation.restore" if restore else "conversation.trash",
        user_id=ctx.user_id,
        target_type="conversation",
        target_id=conv.id,
    )
    await session.commit()
    return conv


async def export_conversation(session: AsyncSession, ctx: AuthContext, conversation_id: str) -> dict[str, Any]:
    conv, msgs = await get_messages(session, ctx, conversation_id)
    return {
        "conversation": {"id": conv.id, "title": conv.title, "agent_id": conv.agent_id, "created_at": conv.created_at},
        "messages": [
            {"id": m.id, "role": m.role, "content": m.content, "created_at": m.created_at, "run_id": m.run_id}
            for m in msgs
        ],
    }


async def start_run(session: AsyncSession, ctx: AuthContext, conversation_id: str, text: str) -> Run:
    """Save the user's message and create a queued run. The caller enqueues it after this returns."""
    require(ctx, "chat:use")
    text = text.strip()
    if not text:
        raise AppError("empty_message", "Write a message first.", 422)
    if len(text) > 50_000:
        raise AppError("message_too_long", "The message is too long.", 413)
    from app.db.models import Organization

    org = await session.get(Organization, ctx.organization_id)
    if org and (org.settings or {}).get("emergency_stop"):
        raise AppError("emergency_stop_engaged", "The emergency stop is engaged. Clear it first.", 423)
    conv = await _conv(session, ctx, conversation_id)
    agent = await session.get(Agent, conv.agent_id)
    if agent is None or agent.deleted_at is not None:
        raise NotFound("Agent")
    if not agent.enabled:
        raise AppError("agent_disabled", "This agent is disabled.", 409)
    version = (
        await session.execute(
            select(AgentVersion).where(AgentVersion.agent_id == agent.id, AgentVersion.version == agent.current_version)
        )
    ).scalar_one()
    connection_id = version.spec.get("connection_id")
    if not connection_id:
        raise AppError("no_connection", "Assign a connection to this agent first.", 409)
    conn = await session.get(ProviderConnection, connection_id)
    if conn is None or conn.organization_id != ctx.organization_id or not conn.enabled:
        raise AppError("connection_unavailable", "The agent's connection is missing or disabled.", 409)
    active = (
        await session.execute(
            select(Run.id).where(
                and_(
                    Run.conversation_id == conv.id, Run.status.in_(("queued", "running", "waiting_approval", "paused"))
                )
            )
        )
    ).first()
    if active is not None:
        raise AppError("run_active", "The agent is still working on the previous message.", 409)
    run = Run(
        id=new_id("run"),
        organization_id=ctx.organization_id,
        agent_id=agent.id,
        agent_version_id=version.id,
        conversation_id=conv.id,
        connection_id=connection_id,
        status="queued",
        input=text,
        created_by=ctx.user_id,
        state={},
    )
    session.add(run)
    await session.flush()
    session.add(
        Message(
            id=new_id("msg"),
            organization_id=ctx.organization_id,
            conversation_id=conv.id,
            run_id=run.id,
            role="user",
            content=text,
        )
    )
    if not conv.title:
        conv.title = text.replace("\n", " ")[:60]
    conv.updated_at = time.time()
    await append_event(
        session,
        organization_id=ctx.organization_id,
        event_type="run.created",
        run_id=run.id,
        agent_id=agent.id,
        payload={
            "input_chars": len(text),
            "conversation_id": conv.id,
            "agent_version": version.version,
            "connection_id": connection_id,
        },
    )
    await audit(
        session,
        ctx.organization_id,
        "run.create",
        user_id=ctx.user_id,
        agent_id=agent.id,
        target_type="run",
        target_id=run.id,
    )
    await session.commit()
    return run
