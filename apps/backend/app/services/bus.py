"""Message bus: direct, topic and broadcast messages with correlation ids and authorization.

Rules: an agent may only talk to agents that share a team with it; topics are ``mission:<id>`` and only members of
that mission's team (or the owner side with `missions:write`) may post; a broadcast reaches the sender's mission/team.
Everything is scoped to the organization.
"""

from __future__ import annotations

import re
import time
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.core.rbac import AuthContext, require
from app.db.models import Agent, AgentMessage, Mission, TeamMember
from app.events.store import append_event

from .errors import AppError, NotFound

TOPIC_OK = re.compile(r"^(mission:[A-Za-z0-9_]{1,60}|[a-z][a-z0-9._-]{0,60})$")
MAX_CONTENT = 8000


def view(m: AgentMessage) -> dict[str, Any]:
    return {
        "id": m.id,
        "kind": m.kind,
        "sender_agent_id": m.sender_agent_id,
        "sender_user_id": m.sender_user_id,
        "recipient_agent_id": m.recipient_agent_id,
        "topic": m.topic,
        "mission_id": m.mission_id,
        "correlation_id": m.correlation_id,
        "content": m.content,
        "created_at": m.created_at,
        "status": m.status,
        "delivered_at": m.delivered_at,
        "acked_at": m.acked_at,
    }


async def _teams_of(session: AsyncSession, org: str, agent_id: str) -> set[str]:
    return set(
        (
            await session.execute(
                select(TeamMember.team_id).where(TeamMember.organization_id == org, TeamMember.agent_id == agent_id)
            )
        ).scalars()
    )


async def _agent(session: AsyncSession, org: str, agent_id: str) -> Agent:
    a = await session.get(Agent, agent_id)
    if a is None or a.organization_id != org or a.deleted_at is not None:
        raise NotFound("Agent")
    return a


async def _mission(session: AsyncSession, org: str, mission_id: str) -> Mission:
    m = await session.get(Mission, mission_id)
    if m is None or m.organization_id != org:
        raise NotFound("Mission")
    return m


async def send(
    session: AsyncSession,
    ctx: AuthContext | None,
    *,
    org: str,
    kind: str,
    content: str,
    sender_agent_id: str | None = None,
    recipient_agent_id: str | None = None,
    topic: str | None = None,
    mission_id: str | None = None,
    correlation_id: str | None = None,
    dedup_key: str | None = None,
) -> AgentMessage:
    """Send as an agent (``sender_agent_id``) or as the signed-in owner side (``ctx``, needs `missions:write`)."""
    if kind not in ("direct", "topic", "broadcast"):
        raise AppError("invalid_kind", "kind must be direct, topic or broadcast.", 422)
    text = content.strip()
    if not text or len(text) > MAX_CONTENT:
        raise AppError("invalid_content", f"A message needs 1 to {MAX_CONTENT} characters.", 422)
    if ctx is not None:
        require(ctx, "missions:write")
        if ctx.organization_id != org:
            raise AppError("forbidden_org", "Wrong organization.", 403)
    elif sender_agent_id is None:
        raise AppError("no_sender", "A message needs a sender.", 422)

    sender_teams: set[str] = set()
    if sender_agent_id:
        await _agent(session, org, sender_agent_id)
        sender_teams = await _teams_of(session, org, sender_agent_id)
        if not sender_teams:
            raise AppError("sender_not_in_team", "The sender is not in any team.", 403)

    mission: Mission | None = None
    if mission_id:
        mission = await _mission(session, org, mission_id)
        if sender_agent_id and mission.team_id not in sender_teams:
            raise AppError("not_in_mission", "The sender is not part of this mission's team.", 403)

    if kind == "direct":
        if not recipient_agent_id:
            raise AppError("no_recipient", "A direct message needs a recipient.", 422)
        await _agent(session, org, recipient_agent_id)
        if sender_agent_id and not (sender_teams & await _teams_of(session, org, recipient_agent_id)):
            raise AppError("no_shared_team", "Agents can only message agents in a shared team.", 403)
        topic = None
    elif kind == "topic":
        if not topic or not TOPIC_OK.match(topic):
            raise AppError("invalid_topic", "A topic message needs a valid topic.", 422)
        if topic.startswith("mission:"):
            mission = await _mission(session, org, topic.split(":", 1)[1])
            mission_id = mission.id
            if sender_agent_id and mission.team_id not in sender_teams:
                raise AppError("not_in_mission", "The sender is not part of this topic's team.", 403)
        elif sender_agent_id:
            raise AppError("topic_forbidden", "Agents may only post to mission topics.", 403)
        recipient_agent_id = None
    else:
        if not mission_id and sender_agent_id is not None and len(sender_teams) != 1:
            raise AppError("broadcast_scope", "A broadcast needs a mission.", 422)
        recipient_agent_id, topic = None, None

    if dedup_key:  # a retry of the same send returns the first message instead of creating a second one
        first = (
            await session.execute(
                select(AgentMessage).where(AgentMessage.organization_id == org, AgentMessage.dedup_key == dedup_key)
            )
        ).scalar_one_or_none()
        if first is not None:
            return first
    msg = AgentMessage(
        id=new_id("amsg"),
        dedup_key=dedup_key,
        organization_id=org,
        kind=kind,
        sender_agent_id=sender_agent_id,
        sender_user_id=ctx.user_id if ctx else None,
        recipient_agent_id=recipient_agent_id,
        topic=topic,
        mission_id=mission_id,
        correlation_id=correlation_id or mission_id or new_id("corr"),
        content=text,
    )
    session.add(msg)
    await session.flush()
    await append_event(
        session,
        organization_id=org,
        event_type="message.sent",
        run_id=mission.run_id if mission else None,
        agent_id=sender_agent_id,
        source_runtime="software_team",
        payload={
            "message_id": msg.id,
            "kind": kind,
            "sender": sender_agent_id or f"user:{ctx.user_id if ctx else ''}",
            "recipient": recipient_agent_id,
            "topic": topic,
            "mission_id": mission_id,
            "correlation_id": msg.correlation_id,
        },
    )
    await session.commit()
    return msg


async def list_messages(
    session: AsyncSession,
    ctx: AuthContext,
    *,
    mission_id: str | None = None,
    agent_id: str | None = None,
    topic: str | None = None,
    after: float = 0,
    limit: int = 100,
) -> list[AgentMessage]:
    """Reading needs `runs:read`; every filter id must belong to the caller's organization."""
    require(ctx, "runs:read")
    stmt = select(AgentMessage).where(
        AgentMessage.organization_id == ctx.organization_id, AgentMessage.created_at > after
    )
    if mission_id:
        await _mission(session, ctx.organization_id, mission_id)
        stmt = stmt.where(AgentMessage.mission_id == mission_id)
    if agent_id:
        await _agent(session, ctx.organization_id, agent_id)
        stmt = stmt.where(
            or_(
                AgentMessage.recipient_agent_id == agent_id,
                AgentMessage.sender_agent_id == agent_id,
                AgentMessage.kind == "broadcast",
            )
        )
    if topic:
        stmt = stmt.where(AgentMessage.topic == topic)
    rows = await session.execute(stmt.order_by(AgentMessage.created_at).limit(max(1, min(limit, 500))))
    return list(rows.scalars())


async def inbox(
    session: AsyncSession, ctx: AuthContext, *, agent_id: str, mission_id: str | None = None, limit: int = 50
) -> list[AgentMessage]:
    """An agent's unacknowledged direct messages, oldest first. Reading them marks them delivered (never twice)."""
    require(ctx, "missions:write")
    await _agent(session, ctx.organization_id, agent_id)
    stmt = select(AgentMessage).where(
        AgentMessage.organization_id == ctx.organization_id,
        AgentMessage.recipient_agent_id == agent_id,
        AgentMessage.status != "acked",
    )
    if mission_id:
        stmt = stmt.where(AgentMessage.mission_id == mission_id)
    rows = list(
        (await session.execute(stmt.order_by(AgentMessage.created_at).limit(max(1, min(limit, 200))))).scalars()
    )
    now = time.time()
    for m in rows:
        if m.status == "sent":
            m.status, m.delivered_at = "delivered", now
    await session.commit()
    return rows


async def ack(session: AsyncSession, ctx: AuthContext, message_id: str) -> AgentMessage:
    """Confirm a message was handled. Acknowledging again changes nothing."""
    require(ctx, "missions:write")
    m = await session.get(AgentMessage, message_id)
    if m is None or m.organization_id != ctx.organization_id:
        raise NotFound("Message")
    if m.status != "acked":
        now = time.time()
        m.status, m.acked_at = "acked", now
        m.delivered_at = m.delivered_at or now
        await session.commit()
    return m


async def unacked_count(session: AsyncSession, org: str, mission_id: str) -> int:
    rows = await session.execute(
        select(AgentMessage.id).where(
            AgentMessage.organization_id == org,
            AgentMessage.mission_id == mission_id,
            AgentMessage.kind == "direct",
            AgentMessage.status != "acked",
        )
    )
    return len(list(rows))
