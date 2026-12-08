from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.agents.role_templates import catalog
from app.db.models import Agent, AgentVersion
from app.services import agents as svc

from .deps import Ctx, Session

router = APIRouter(prefix="/agents", tags=["agents"])
templates_router = APIRouter(prefix="/agent-templates", tags=["agents"])


@templates_router.get("")
async def agent_templates(ctx: Ctx) -> dict[str, Any]:
    """Role templates (tools, limits, colour) and team profiles; the interface keeps a built-in copy as a fallback."""
    return catalog()


def _view(agent: Agent, version: AgentVersion) -> dict[str, Any]:
    return {
        "id": agent.id,
        "name": agent.name,
        "description": agent.description,
        "avatar_color": agent.avatar_color,
        "enabled": agent.enabled,
        "current_version": agent.current_version,
        "spec": version.spec,
        "created_at": agent.created_at,
        "updated_at": agent.updated_at,
    }


def _version_view(v: AgentVersion) -> dict[str, Any]:
    return {
        "id": v.id,
        "version": v.version,
        "note": v.note,
        "created_by": v.created_by,
        "created_at": v.created_at,
        "spec": v.spec,
    }


class UpdateBody(BaseModel):
    spec: svc.AgentSpec
    note: str = Field(default="", max_length=300)


class EnabledBody(BaseModel):
    enabled: bool


@router.get("")
async def list_agents(ctx: Ctx, session: Session) -> dict[str, Any]:
    return {"agents": [_view(a, v) for a, v in await svc.list_agents(session, ctx)]}


@router.post("", status_code=201)
async def create(spec: svc.AgentSpec, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    a, v = await svc.create_agent(session, ctx, spec, request.app.state.c.gateway)
    return _view(a, v)


@router.get("/{agent_id}")
async def get(agent_id: str, ctx: Ctx, session: Session) -> dict[str, Any]:
    a, v = await svc.get_agent(session, ctx, agent_id)
    return _view(a, v)


@router.get("/{agent_id}/policy")
async def policy(agent_id: str, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    return await svc.policy_view(session, ctx, agent_id, request.app.state.c.gateway)


@router.put("/{agent_id}")
async def update(agent_id: str, body: UpdateBody, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    a, v = await svc.update_agent(session, ctx, agent_id, body.spec, request.app.state.c.gateway, body.note)
    return _view(a, v)


@router.post("/{agent_id}/clone", status_code=201)
async def clone(agent_id: str, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    a, v = await svc.clone_agent(session, ctx, agent_id, request.app.state.c.gateway)
    return _view(a, v)


@router.post("/{agent_id}/enabled")
async def enabled(agent_id: str, body: EnabledBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    await svc.set_enabled(session, ctx, agent_id, body.enabled)
    a, v = await svc.get_agent(session, ctx, agent_id)
    return _view(a, v)


@router.delete("/{agent_id}", status_code=204)
async def delete(agent_id: str, ctx: Ctx, session: Session) -> None:
    await svc.delete_agent(session, ctx, agent_id)


@router.get("/{agent_id}/versions")
async def versions(agent_id: str, ctx: Ctx, session: Session) -> dict[str, Any]:
    return {"versions": [_version_view(v) for v in await svc.list_versions(session, ctx, agent_id)]}


@router.get("/{agent_id}/diff")
async def diff(agent_id: str, ctx: Ctx, session: Session, a: int, b: int) -> dict[str, Any]:
    return {"from": a, "to": b, "changes": await svc.diff_versions(session, ctx, agent_id, a, b)}
