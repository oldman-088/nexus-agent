from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import BaseModel, Field

from app.connections.base import ConnectionFailure
from app.connections.bridge_client import BridgeUnavailable
from app.connections.ollama import DEFAULT_URL, OllamaConnection
from app.core.rbac import require
from app.services import connections as svc
from app.services import provider_status
from app.services.errors import AppError

from .deps import Ctx, Session

router = APIRouter(prefix="/connections", tags=["connections"])


class ApiSettingBody(BaseModel):
    enabled: bool


class PullBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    base_url: str = DEFAULT_URL


@router.get("")
async def list_connections(ctx: Ctx, session: Session) -> dict[str, Any]:
    return {
        "connections": [svc.public_view(r) for r in await svc.list_connections(session, ctx)],
        "api_enabled": await svc.api_enabled(session, ctx.organization_id),
    }


@router.get("/overview")
async def overview(ctx: Ctx, session: Session) -> dict[str, Any]:
    """Every connection with its last check, who uses it, its backups, and what it really did (stored, instant)."""
    return {"connections": await provider_status.overview(session, ctx)}


@router.post("/check")
async def check_all(ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    await provider_status.check_all(session, ctx, request.app.state.c.factory)
    return {"connections": await provider_status.overview(session, ctx)}


@router.post("/{connection_id}/check")
async def check_one(connection_id: str, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    await provider_status.check_one(session, ctx, request.app.state.c.factory, connection_id)
    rows = await provider_status.overview(session, ctx)
    return next(r for r in rows if r["id"] == connection_id)


@router.post("", status_code=201)
async def create(body: svc.ConnectionBody, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    c = request.app.state.c
    return svc.public_view(await svc.create_connection(session, ctx, body, c.bridge, c.secrets))


@router.patch("/{connection_id}")
async def patch(
    connection_id: str, body: svc.ConnectionPatch, ctx: Ctx, session: Session, request: Request
) -> dict[str, Any]:
    return svc.public_view(await svc.update_connection(session, ctx, connection_id, body, request.app.state.c.secrets))


@router.delete("/{connection_id}", status_code=204)
async def delete(connection_id: str, ctx: Ctx, session: Session) -> None:
    await svc.delete_connection(session, ctx, connection_id)


@router.get("/{connection_id}/status")
async def status(connection_id: str, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    """Live capabilities and health of one connection (honest: unknown stays unknown)."""
    require(ctx, "connections:read")
    row = await svc.get_connection(session, ctx, connection_id)
    try:
        conn = await request.app.state.c.factory.build(session, row)
        health = await asyncio.wait_for(conn.health(), 8)
        caps = await asyncio.wait_for(conn.capabilities(), 8)
        return {"health": health.model_dump(), "capabilities": caps.model_dump()}
    except ConnectionFailure as exc:
        return {
            "health": {
                "state": "not_configured" if exc.code in ("api_disabled", "no_credential") else "unavailable",
                "detail": exc.code,
                "queue": None,
            },
            "capabilities": None,
        }
    except TimeoutError:
        return {"health": {"state": "unavailable", "detail": "timeout", "queue": None}, "capabilities": None}


@router.put("/settings/api")
async def set_api(body: ApiSettingBody, ctx: Ctx, session: Session) -> dict[str, bool]:
    await svc.set_api_enabled(session, ctx, body.enabled)
    return {"api_enabled": body.enabled}


@router.get("/bridge/tabs")
async def bridge_tabs(ctx: Ctx, request: Request) -> dict[str, Any]:
    """Tabs the local bridge currently knows (used by the browser-connection wizard)."""
    require(ctx, "connections:read")
    bridge = request.app.state.c.bridge
    try:
        return {"available": True, "tabs": await bridge.tabs()}
    except BridgeUnavailable:
        return {"available": False, "tabs": []}


@router.get("/bridge/token")
async def bridge_token(ctx: Ctx, request: Request) -> dict[str, Any]:
    """The local bridge token, so the web app can connect without pasting it. Owner-level permission only."""
    require(ctx, "connections:write")
    c = request.app.state.c
    # the file is named too: a backend started with its own bridge folder must not point the owner at the default one
    return {"token": c.bridge.api_token(), "token_file": str(c.settings.bridge_state_dir / "api-token")}


def _ollama(cid: str, model: str, base_url: str) -> OllamaConnection:
    try:
        return OllamaConnection(cid, model, base_url)
    except ConnectionFailure as exc:  # an address that is not on this machine
        raise AppError(exc.code, exc.message, 422) from exc


@router.get("/local/models")
async def local_models(ctx: Ctx, base_url: str = DEFAULT_URL) -> dict[str, Any]:
    require(ctx, "connections:read")
    conn = _ollama("probe", "", base_url)
    try:
        return {"available": True, "models": await conn.list_models()}
    except ConnectionFailure:
        return {"available": False, "models": []}


@router.post("/local/pull", status_code=202)
async def pull(body: PullBody, ctx: Ctx, tasks: BackgroundTasks) -> dict[str, str]:
    require(ctx, "connections:write")
    conn = _ollama("pull", body.name, body.base_url)

    async def run() -> None:
        try:
            await conn.pull_model(body.name)
        except ConnectionFailure:
            return

    tasks.add_task(run)
    return {"status": "started"}
