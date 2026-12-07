"""What each team leader of a mission is doing: its team, the tasks of each member, its directives, its requests for
support and the consolidated report it gave the general manager. Everything here is read from what was recorded."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import AuthContext, require
from app.db.models import Agent, AgentMessage, AgentVersion, Mission, Task, TeamMember

from .errors import NotFound


async def mission_squads(session: AsyncSession, ctx: AuthContext, mission_id: str) -> list[dict[str, Any]]:
    require(ctx, "missions:read")
    m = await session.get(Mission, mission_id)
    if m is None or m.organization_id != ctx.organization_id:
        raise NotFound("Mission")
    members = list((await session.execute(select(TeamMember).where(TeamMember.team_id == m.team_id))).scalars())
    leaders = [x for x in members if x.role == "leader"]
    if not leaders:
        return []
    workers_of_team = [x.agent_id for x in members if x.role not in ("manager", "reviewer", "leader")]
    stored = (m.state or {}).get("squads")
    squads: dict[str, list[str]] = (
        {str(k): [str(i) for i in v] for k, v in stored.items()}
        if isinstance(stored, dict) and stored
        else {leaders[0].agent_id: workers_of_team}
    )
    tasks = [
        t
        for t in (
            await session.execute(select(Task).where(Task.mission_id == m.id).order_by(Task.created_at))
        ).scalars()
        if t.status != "replaced"
    ]
    key_of = {t.id: t.key for t in tasks}
    role_of = {x.agent_id: x.role for x in members}
    info: dict[str, dict[str, Any]] = {}

    async def agent_info(agent_id: str) -> dict[str, Any]:
        if agent_id not in info:
            a = await session.get(Agent, agent_id)
            spec: dict[str, Any] = {}
            if a is not None:
                spec = (
                    await session.execute(
                        select(AgentVersion.spec).where(
                            AgentVersion.agent_id == a.id, AgentVersion.version == a.current_version
                        )
                    )
                ).scalar_one_or_none() or {}
            info[agent_id] = {
                "agent_id": agent_id,
                "name": a.name if a else agent_id,
                "specialization": spec.get("specialization") or "",
                "skills": list(spec.get("skills") or []),
            }
        return info[agent_id]

    reports = (m.state or {}).get("squad_reports") or {}
    out: list[dict[str, Any]] = []
    for leader in leaders:
        msgs = list(
            (
                await session.execute(
                    select(AgentMessage)
                    .where(AgentMessage.mission_id == m.id, AgentMessage.sender_agent_id == leader.agent_id)
                    .order_by(AgentMessage.created_at)
                )
            ).scalars()
        )
        directives, support = [], []
        for msg in msgs:
            parts = (msg.dedup_key or "").split(":")
            if parts[0] == "brief" and len(parts) >= 2:
                directives.append(
                    {
                        "task_key": key_of.get(parts[1], parts[1]),
                        "to_agent_id": msg.recipient_agent_id,
                        "text": msg.content,
                    }
                )
            elif parts[0] == "support" and len(parts) >= 2:
                support.append({"task_key": key_of.get(parts[1], parts[1]), "text": msg.content, "at": msg.created_at})
        members_out = []
        for wid in squads.get(leader.agent_id, []):
            mine = [t for t in tasks if t.assigned_agent_id == wid]
            members_out.append(
                {
                    **await agent_info(wid),
                    "role": role_of.get(wid, ""),
                    "tasks": [{"id": t.id, "key": t.key, "title": t.title, "status": t.status} for t in mine],
                }
            )
        member_ids = set(squads.get(leader.agent_id, []))
        out.append(
            {
                "leader": {**await agent_info(leader.agent_id), "role": "leader"},
                "members": members_out,
                "directives": directives,
                "support_requests": support,
                "stuck": [
                    {"task_key": t.key, "status": t.status, "attempts": t.attempts}
                    for t in tasks
                    if t.assigned_agent_id in member_ids and (t.status == "failed" or t.attempts > 1)
                ],
                "report": reports.get(leader.agent_id),
            }
        )
    return out
