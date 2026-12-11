"""Teams: structure editor backend (members, roles, capabilities, pattern, limits)."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.core.rbac import AuthContext, require
from app.db.models import Agent, Mission, Team, TeamMember
from app.workforce.context import DEFAULT_LIMITS, HARD_CAPS

from .audit import audit
from .errors import AppError, NotFound

ROLE_OK = re.compile(r"^[a-z][a-z0-9_-]{0,29}$")


class MemberBody(BaseModel):
    agent_id: str
    role: str = Field(min_length=1, max_length=30)
    capabilities: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("role")
    @classmethod
    def _role(cls, v: str) -> str:
        v = v.strip().lower()
        if not ROLE_OK.match(v):
            raise ValueError("role must be a short lowercase word")
        return v

    @field_validator("capabilities")
    @classmethod
    def _caps(cls, v: list[str]) -> list[str]:
        out = [c.strip().lower() for c in v if c.strip()]
        if any(not ROLE_OK.match(c) for c in out):
            raise ValueError("capabilities must be short lowercase words")
        return list(dict.fromkeys(out))


class TeamBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    pattern: Literal["sequential", "hierarchical", "parallel", "selector"] = "hierarchical"
    limits: dict[str, float] = Field(default_factory=dict)  # whole numbers, except retry_backoff_s (seconds)
    members: list[MemberBody] = Field(default_factory=list, max_length=30)


def clean_limits(limits: dict[str, float]) -> dict[str, float]:
    out: dict[str, float] = {}
    for k, v in limits.items():
        if k not in HARD_CAPS:
            raise AppError("invalid_limit", f"Unknown limit: {k}", 422)
        lowest = 1 if k in ("max_workers", "max_concurrency", "timeout_s") else 0
        if not 0 <= v <= HARD_CAPS[k] or (k in ("max_workers", "max_concurrency", "timeout_s") and v < 1):
            raise AppError(
                "invalid_limit",
                f"{k} must be between {lowest} and {HARD_CAPS[k]}.",
                422,
            )
        out[k] = float(v) if k in ("retry_backoff_s", "recovery_backoff_s", "recovery_backoff_max_s") else int(v)
    return out


def view(team: Team, members: list[TeamMember], agents: dict[str, Agent]) -> dict[str, Any]:
    return {
        "id": team.id,
        "name": team.name,
        "description": team.description,
        "pattern": team.pattern,
        "limits": {**DEFAULT_LIMITS, **(team.limits or {})},
        "kind": team.kind,
        "mission_id": team.mission_id,
        "created_at": team.created_at,
        "members": [
            {
                "id": m.id,
                "agent_id": m.agent_id,
                "agent_name": agents[m.agent_id].name if m.agent_id in agents else "",
                "avatar_color": agents[m.agent_id].avatar_color if m.agent_id in agents else "",
                "role": m.role,
                "capabilities": m.capabilities or [],
                "position": m.position,
            }
            for m in members
        ],
    }


async def _agents(session: AsyncSession, org: str, ids: list[str]) -> dict[str, Agent]:
    rows = (
        (await session.execute(select(Agent).where(Agent.organization_id == org, Agent.id.in_(ids)))).scalars().all()
        if ids
        else []
    )
    return {a.id: a for a in rows if a.deleted_at is None}


async def _set_members(session: AsyncSession, ctx: AuthContext, team: Team, members: list[MemberBody]) -> None:
    ids = [m.agent_id for m in members]
    if len(set(ids)) != len(ids):
        raise AppError("duplicate_member", "An agent can be in a team only once.", 422)
    if sum(1 for m in members if m.role == "leader") > 1:
        raise AppError("multiple_leaders", "A team has at most one leader.", 422)
    found = await _agents(session, ctx.organization_id, ids)
    missing = [i for i in ids if i not in found]
    if missing:
        raise AppError("agent_not_found", "One of the agents does not exist.", 422)
    for old in (await session.execute(select(TeamMember).where(TeamMember.team_id == team.id))).scalars():
        await session.delete(old)
    await session.flush()
    for i, m in enumerate(members):
        session.add(
            TeamMember(
                id=new_id("tmem"),
                organization_id=ctx.organization_id,
                team_id=team.id,
                agent_id=m.agent_id,
                role=m.role,
                capabilities=m.capabilities,
                position=i,
            )
        )


async def get_team(session: AsyncSession, ctx: AuthContext, team_id: str) -> Team:
    team = await session.get(Team, team_id)
    if team is None or team.organization_id != ctx.organization_id:
        raise NotFound("Team")
    return team


async def team_view(session: AsyncSession, team: Team) -> dict[str, Any]:
    members = list(
        (
            await session.execute(select(TeamMember).where(TeamMember.team_id == team.id).order_by(TeamMember.position))
        ).scalars()
    )
    return view(team, members, await _agents(session, team.organization_id, [m.agent_id for m in members]))


async def list_teams(session: AsyncSession, ctx: AuthContext, include_temporary: bool = False) -> list[dict[str, Any]]:
    """The owner's teams. Temporary mission teams are left out unless asked for: they belong to their mission."""
    require(ctx, "agents:read")
    query = select(Team).where(Team.organization_id == ctx.organization_id)
    if not include_temporary:
        query = query.where(Team.kind == "permanent")
    teams = (await session.execute(query.order_by(Team.created_at))).scalars().all()
    return [await team_view(session, t) for t in teams]


async def create_team(session: AsyncSession, ctx: AuthContext, body: TeamBody) -> dict[str, Any]:
    require(ctx, "agents:write")
    team = Team(
        id=new_id("team"),
        organization_id=ctx.organization_id,
        name=body.name.strip(),
        description=body.description,
        pattern=body.pattern,
        limits=clean_limits(body.limits),
        created_by=ctx.user_id,
    )
    session.add(team)
    await session.flush()
    await _set_members(session, ctx, team, body.members)
    await audit(session, ctx.organization_id, "team.create", user_id=ctx.user_id, target_type="team", target_id=team.id)
    await session.commit()
    return await team_view(session, team)


async def update_team(session: AsyncSession, ctx: AuthContext, team_id: str, body: TeamBody) -> dict[str, Any]:
    require(ctx, "agents:write")
    team = await get_team(session, ctx, team_id)
    if team.kind != "permanent":
        raise AppError(
            "team_is_temporary", "A temporary mission team is managed by its manager and cannot be edited.", 409
        )
    team.name, team.description, team.pattern, team.limits = (
        body.name.strip(),
        body.description,
        body.pattern,
        clean_limits(body.limits),
    )
    await _set_members(session, ctx, team, body.members)
    await audit(session, ctx.organization_id, "team.update", user_id=ctx.user_id, target_type="team", target_id=team.id)
    await session.commit()
    return await team_view(session, team)


async def delete_team(session: AsyncSession, ctx: AuthContext, team_id: str) -> None:
    require(ctx, "agents:write")
    team = await get_team(session, ctx, team_id)
    used = (
        await session.execute(select(func.count()).select_from(Mission).where(Mission.team_id == team.id))
    ).scalar_one()
    if used:
        raise AppError("in_use", "This team has missions; they must stay readable.", 409)
    await session.delete(team)
    await audit(session, ctx.organization_id, "team.delete", user_id=ctx.user_id, target_type="team", target_id=team_id)
    await session.commit()


def check_ready(members: list[TeamMember], agents: dict[str, Agent]) -> None:
    """A software team needs a manager, at least one worker and a reviewer, all enabled."""
    roles = [m.role for m in members]
    if "manager" not in roles:
        raise AppError("team_no_manager", "The team needs a member with the role “manager”.", 422)
    if "reviewer" not in roles:
        raise AppError("team_no_reviewer", "The team needs a member with the role “reviewer”.", 422)
    if not any(r not in ("manager", "reviewer", "leader") for r in roles):
        raise AppError("team_no_worker", "The team needs at least one worker (for example a “coder”).", 422)
    for m in members:
        a = agents.get(m.agent_id)
        if a is None or not a.enabled:
            raise AppError("agent_disabled", f"{a.name if a else 'A team member'} is disabled or missing.", 422)
