"""Automatic delegation: the manager decides what an ordinary chat message is.

Off by default and per conversation (``Conversation.settings["auto_delegate"]``). When it is on, one single-turn call
to the manager's own connection classifies the message:

* ``chat``  conversation: the normal chat run answers it (the same as with the switch off);
* ``work``  a concrete job for the manager's permanent team: a mission with that team;
* ``team``  a job that needs several specializations: a mission where the manager forms a temporary team.

The safe answer is always ``chat``: an unreadable reply, a failed call or a manager without a team never starts work.
A mission started here goes through the same policies as any other (plan approval, merge, tool approvals).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connections.base import ChatMessage, ConnectionFailure, GenerationRequest
from app.core.ids import new_id
from app.db.models import Agent, AgentVersion, Conversation, Message, ProviderConnection, Team, TeamMember
from app.workforce import prompts as P
from app.workforce.plan import extract_json

KINDS = ("chat", "work", "team")


@dataclass
class Decision:
    kind: str
    title: str = ""
    reason: str = ""


def enabled(conv: Conversation) -> bool:
    return bool((conv.settings or {}).get("auto_delegate"))


async def manager_team(session: AsyncSession, organization_id: str, agent_id: str) -> Team | None:
    """The permanent team this agent manages (the oldest one when it manages several)."""
    return (
        (
            await session.execute(
                select(Team)
                .join(TeamMember, TeamMember.team_id == Team.id)
                .where(
                    Team.organization_id == organization_id,
                    Team.kind == "permanent",
                    TeamMember.agent_id == agent_id,
                    TeamMember.role == "manager",
                )
                .order_by(Team.created_at)
            )
        )
        .scalars()
        .first()
    )


def parse(text: str) -> Decision:
    try:
        data = extract_json(text)
        kind = str(data.get("decision", "")).strip().lower()
    except (ValueError, AttributeError):
        return Decision("chat", reason="unreadable_reply")
    if kind not in KINDS:
        return Decision("chat", reason="unknown_decision")
    return Decision(kind, str(data.get("title") or "")[:200].strip(), str(data.get("reason") or "")[:300])


async def decide(c: Any, session: AsyncSession, team: Team, manager_id: str, message: str) -> Decision:
    members = list((await session.execute(select(TeamMember).where(TeamMember.team_id == team.id))).scalars())
    roster = [(m.role, list(m.capabilities or [])) for m in members if m.role not in ("manager", "reviewer", "leader")]
    agent = await session.get(Agent, manager_id)
    assert agent is not None
    spec = (
        await session.execute(
            select(AgentVersion.spec).where(
                AgentVersion.agent_id == agent.id, AgentVersion.version == agent.current_version
            )
        )
    ).scalar_one()
    row = await session.get(ProviderConnection, spec.get("connection_id") or "")
    if row is None or not row.enabled:
        return Decision("chat", reason="no_connection")
    deps = c.workforce.d
    try:
        conn = await deps.build_connection(session, row)
        parts: list[str] = []
        request = GenerationRequest(
            messages=[
                ChatMessage(
                    role="system", content=f"You are {agent.name}, the manager. {spec.get('instructions', '')}"
                ),
                ChatMessage(role="user", content=P.delegation_prompt(message, roster)),
            ],
            timeout_s=60.0,
        )
        async for chunk in conn.stream(request):
            if chunk.text:
                parts.append(chunk.text)
            if chunk.result is not None and chunk.result.content:
                parts = [chunk.result.content]  # the final text, not the redrawn pieces
    except ConnectionFailure:
        return Decision("chat", reason="classifier_failed")
    return parse("".join(parts))


async def acknowledge(
    session: AsyncSession, conv: Conversation, decision: Decision, mission_id: str, team: Team
) -> None:
    """The manager's visible answer: what it decided and where the work is."""
    session.add(
        Message(
            id=new_id("msg"),
            organization_id=conv.organization_id,
            conversation_id=conv.id,
            run_id=None,
            role="assistant",
            content=f"{decision.reason or 'Taking this on.'}".strip(),
            meta={
                "kind": "delegation",
                "mission_id": mission_id,
                "decision": decision.kind,
                "team_id": team.id,
                "team_name": team.name,
            },
        )
    )
    conv.updated_at = time.time()
