"""Agents with immutable versions. Every save that changes the configuration creates a new version."""

from __future__ import annotations

import json
import time
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import agent_permissions, retry_policy
from app.core.ids import new_id
from app.core.rbac import AuthContext, require
from app.db.models import Agent, AgentVersion, KnowledgeBase, McpServer, ProviderConnection
from app.mcp.service import tool_name
from app.runtimes.adapters import autogen
from app.tools.gateway import ToolGateway

from .audit import audit
from .errors import AppError, NotFound


class Limits(BaseModel):
    max_steps: int = Field(default=30, ge=1, le=200)
    timeout_s: int = Field(default=1800, ge=10, le=14400)
    max_tool_calls: int = Field(default=30, ge=0, le=200)


class ModelSettings(BaseModel):
    model: str | None = Field(default=None, max_length=120)
    max_tokens: int | None = Field(default=None, ge=1, le=200_000)


class Middleware(BaseModel):
    blocked_terms: list[str] = Field(default_factory=list, max_length=50)
    summarize_after_chars: int | None = Field(default=None, ge=500, le=200_000)


class AgentSpec(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    role: str = Field(default="", max_length=500)
    # What the agent is professionally, independent of the model or connection that runs it.
    specialization: str = Field(default="", max_length=120)
    skills: list[str] = Field(default_factory=list, max_length=30)
    responsibilities: str = Field(default="", max_length=2000)
    goal: str = Field(default="", max_length=1000)
    instructions: str = Field(default="", max_length=20_000)
    runtime: Literal["native", "autogen"] = "native"
    connection_id: str | None = None
    # tried in order when the main connection cannot answer (never when it needs a person)
    fallback_connection_ids: list[str] = Field(default_factory=list, max_length=3)
    model_settings: ModelSettings = Field(default_factory=ModelSettings)
    tools: list[str] = Field(default_factory=list)
    tool_config: dict[str, dict[str, Any]] = Field(default_factory=dict)
    approval_tools: list[str] = Field(default_factory=list)
    limits: Limits = Field(default_factory=Limits)
    permissions: dict[str, Any] = Field(default_factory=dict)
    # This agent's own retry rules for a mission task, always inside the mission's limits (see core/retry_policy.py).
    retry_policy: dict[str, Any] = Field(default_factory=dict)
    middleware: Middleware = Field(default_factory=Middleware)
    avatar_color: str = Field(default="#6aa6ff", pattern=r"^#[0-9a-fA-F]{6}$")

    @field_validator("tools", "approval_tools")
    @classmethod
    def _unique(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(v))

    @field_validator("retry_policy")
    @classmethod
    def _retry_policy(cls, v: dict[str, Any]) -> dict[str, Any]:
        return retry_policy.validate(v)

    @field_validator("permissions")
    @classmethod
    def _permissions(cls, v: dict[str, Any]) -> dict[str, Any]:
        return agent_permissions.validate(v)

    @field_validator("skills")
    @classmethod
    def _skills(cls, v: list[str]) -> list[str]:
        cleaned = [s.strip().lower()[:60] for s in v if s and s.strip()]
        return list(dict.fromkeys(cleaned))

    def snapshot(self) -> dict[str, Any]:
        data = self.model_dump()
        data["limits"] = self.limits.model_dump()
        return data


def _canon(spec: dict[str, Any]) -> str:
    return json.dumps(spec, sort_keys=True, ensure_ascii=False)


async def _check_refs(session: AsyncSession, org: str, spec: AgentSpec, gateway: ToolGateway) -> None:
    extra = {n for n in spec.tools if n.startswith("mcp__")}
    if extra:
        servers = (await session.execute(select(McpServer).where(McpServer.organization_id == org))).scalars()
        extra -= {tool_name(v.slug, str(t.get("name", ""))) for v in servers for t in v.tools}
    unknown = sorted(extra) or [t for t in spec.tools if not t.startswith("mcp__") and gateway.get(t) is None]
    for base_id in spec.tool_config.get("knowledge_search", {}).get("knowledge_bases", []):
        base = await session.get(KnowledgeBase, str(base_id))
        if base is None or base.organization_id != org:
            raise AppError("unknown_knowledge_base", "Unknown knowledge base.", 422)
    if unknown:
        raise AppError("unknown_tool", f"Unknown tool: {unknown[0]}", 422)
    if spec.runtime == "autogen":
        if not autogen.installed():
            raise AppError("runtime_not_installed", "The AutoGen adapter is not installed.", 422)
        if spec.tools:
            raise AppError("runtime_no_tools", "The AutoGen adapter does not support tools.", 422)
    if any(t not in spec.tools for t in spec.approval_tools):
        raise AppError("invalid_approval_tool", "approval_tools must be a subset of tools.", 422)
    if spec.connection_id:
        conn = await session.get(ProviderConnection, spec.connection_id)
        if conn is None or conn.organization_id != org or not conn.enabled:
            raise AppError("invalid_connection", "That connection does not exist or is disabled.", 422)


async def _get(session: AsyncSession, ctx: AuthContext, agent_id: str, *, include_deleted: bool = False) -> Agent:
    agent = await session.get(Agent, agent_id)
    if (
        agent is None
        or agent.organization_id != ctx.organization_id
        or (agent.deleted_at is not None and not include_deleted)
    ):
        raise NotFound("Agent")
    return agent


async def _version(session: AsyncSession, agent_id: str, version: int) -> AgentVersion:
    row = (
        await session.execute(
            select(AgentVersion).where(AgentVersion.agent_id == agent_id, AgentVersion.version == version)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFound("Version")
    return row


async def create_agent(
    session: AsyncSession, ctx: AuthContext, spec: AgentSpec, gateway: ToolGateway
) -> tuple[Agent, AgentVersion]:
    require(ctx, "agents:write")
    await _check_refs(session, ctx.organization_id, spec, gateway)
    agent = Agent(
        id=new_id("agent"),
        organization_id=ctx.organization_id,
        name=spec.name,
        description=spec.description,
        avatar_color=spec.avatar_color,
        created_by=ctx.user_id,
    )
    session.add(agent)
    await session.flush()
    version = AgentVersion(
        id=new_id("agv"),
        organization_id=ctx.organization_id,
        agent_id=agent.id,
        version=1,
        spec=spec.snapshot(),
        note="created",
        created_by=ctx.user_id,
    )
    session.add(version)
    await audit(
        session, ctx.organization_id, "agent.create", user_id=ctx.user_id, target_type="agent", target_id=agent.id
    )
    await session.commit()
    return agent, version


async def update_agent(
    session: AsyncSession, ctx: AuthContext, agent_id: str, spec: AgentSpec, gateway: ToolGateway, note: str = ""
) -> tuple[Agent, AgentVersion]:
    require(ctx, "agents:write")
    agent = await _get(session, ctx, agent_id)
    await _check_refs(session, ctx.organization_id, spec, gateway)
    current = await _version(session, agent.id, agent.current_version)
    snap = spec.snapshot()
    if _canon(snap) == _canon(current.spec):
        return agent, current  # nothing changed: no new version
    version = AgentVersion(
        id=new_id("agv"),
        organization_id=ctx.organization_id,
        agent_id=agent.id,
        version=agent.current_version + 1,
        spec=snap,
        note=note[:300],
        created_by=ctx.user_id,
    )
    session.add(version)
    agent.current_version = version.version
    agent.name, agent.description, agent.avatar_color = spec.name, spec.description, spec.avatar_color
    agent.updated_at = time.time()
    await audit(
        session,
        ctx.organization_id,
        "agent.update",
        user_id=ctx.user_id,
        target_type="agent",
        target_id=agent.id,
        details={"version": version.version},
    )
    await session.commit()
    return agent, version


async def clone_agent(
    session: AsyncSession, ctx: AuthContext, agent_id: str, gateway: ToolGateway
) -> tuple[Agent, AgentVersion]:
    require(ctx, "agents:write")
    agent = await _get(session, ctx, agent_id)
    current = await _version(session, agent.id, agent.current_version)
    spec = AgentSpec.model_validate({**current.spec, "name": f"{agent.name} (copy)"[:120]})
    return await create_agent(session, ctx, spec, gateway)


async def set_enabled(session: AsyncSession, ctx: AuthContext, agent_id: str, enabled: bool) -> Agent:
    require(ctx, "agents:write")
    agent = await _get(session, ctx, agent_id)
    agent.enabled = enabled
    await audit(
        session,
        ctx.organization_id,
        "agent.enable" if enabled else "agent.disable",
        user_id=ctx.user_id,
        target_type="agent",
        target_id=agent.id,
    )
    await session.commit()
    return agent


async def delete_agent(session: AsyncSession, ctx: AuthContext, agent_id: str) -> None:
    require(ctx, "agents:write")
    agent = await _get(session, ctx, agent_id)
    agent.deleted_at = time.time()
    agent.enabled = False
    await audit(
        session, ctx.organization_id, "agent.delete", user_id=ctx.user_id, target_type="agent", target_id=agent.id
    )
    await session.commit()


async def list_agents(session: AsyncSession, ctx: AuthContext) -> list[tuple[Agent, AgentVersion]]:
    require(ctx, "agents:read")
    agents = (
        (
            await session.execute(
                select(Agent)
                .where(Agent.organization_id == ctx.organization_id, Agent.deleted_at.is_(None))
                .order_by(Agent.created_at)
            )
        )
        .scalars()
        .all()
    )
    out = []
    for a in agents:
        out.append((a, await _version(session, a.id, a.current_version)))
    return out


async def get_agent(session: AsyncSession, ctx: AuthContext, agent_id: str) -> tuple[Agent, AgentVersion]:
    require(ctx, "agents:read")
    agent = await _get(session, ctx, agent_id)
    return agent, await _version(session, agent.id, agent.current_version)


async def list_versions(session: AsyncSession, ctx: AuthContext, agent_id: str) -> list[AgentVersion]:
    require(ctx, "agents:read")
    await _get(session, ctx, agent_id)
    rows = await session.execute(
        select(AgentVersion).where(AgentVersion.agent_id == agent_id).order_by(AgentVersion.version.desc())
    )
    return list(rows.scalars())


async def diff_versions(session: AsyncSession, ctx: AuthContext, agent_id: str, a: int, b: int) -> list[dict[str, Any]]:
    require(ctx, "agents:read")
    await _get(session, ctx, agent_id)
    va, vb = await _version(session, agent_id, a), await _version(session, agent_id, b)
    out = []
    for key in sorted(set(va.spec) | set(vb.spec)):
        if va.spec.get(key) != vb.spec.get(key):
            out.append({"field": key, "before": va.spec.get(key), "after": vb.spec.get(key)})
    return out


async def policy_view(
    session: AsyncSession, ctx: AuthContext, agent_id: str, gateway: ToolGateway
) -> dict[str, Any]:
    """What this agent may do and how it retries, per team it works in: the role's maximum, what the agent's own
    settings narrow it to, and the retry policy after the team and system ceilings. Read-only; nothing here grants."""
    from app.db.models import Team, TeamMember
    from app.workforce.context import DEFAULT_LIMITS

    agent, version = await get_agent(session, ctx, agent_id)
    spec = version.spec or {}
    own_perms = agent_permissions.clean(spec.get("permissions"))
    own_retry = retry_policy.clean(spec.get("retry_policy"))
    tools = []
    for name in spec.get("tools") or []:
        tool = gateway.get(str(name))
        risk = tool.risk if tool is not None else "medium"  # an MCP tool or an unknown one is never assumed low risk
        why = agent_permissions.tool_denied(spec.get("permissions"), str(name), risk)
        tools.append({"name": str(name), "risk": risk, "allowed": why is None, "denied_because": why})
    memberships = (
        await session.execute(
            select(TeamMember, Team)
            .join(Team, Team.id == TeamMember.team_id)
            .where(TeamMember.agent_id == agent.id, Team.organization_id == ctx.organization_id)
        )
    ).all()
    teams = []
    for member, team in memberships:
        role_max = agent_permissions.role_permissions(member.role)
        granted = agent_permissions.effective(member.role, spec.get("permissions"))
        limits = {**DEFAULT_LIMITS, **(team.limits or {})}
        eff = retry_policy.effective(spec.get("retry_policy"), limits)
        teams.append(
            {
                "team_id": team.id,
                "team_name": team.name,
                "role": member.role,
                "role_maximum": sorted(role_max),
                "effective": sorted(granted),
                "narrowed_away": sorted(role_max - granted),
                "retry": {
                    "team_max_retries": int(limits["max_retries"]),
                    "max_retries": eff.max_retries,
                    "retry_on": list(eff.retry_on),
                    "backoff_s": eff.backoff_s,
                    "backoff_max_s": eff.backoff_max_s,
                    "use_fallback": eff.use_fallback,
                },
            }
        )
    return {
        "agent_id": agent.id,
        "requested": {"permissions": own_perms, "retry_policy": own_retry},
        "all_actions": sorted(agent_permissions.ALL_ACTIONS),
        "risks": list(agent_permissions.RISKS),
        "retry_classes": list(retry_policy.RETRY_CLASSES),
        "tools": tools,
        "teams": teams,
        "note": "A mission's own limits can only lower the retry numbers further; settings can only narrow a role.",
    }
