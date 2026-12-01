"""Registered servers, health, and their tools as entries of the tool registry (per organization)."""

from __future__ import annotations

import logging
import re
import time
from typing import Any

from jsonschema import SchemaError
from jsonschema.validators import validator_for
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import Database
from app.db.models import McpServer
from app.services.notifications import notify
from app.tools.registry import ToolContext, ToolDef, ToolError

from . import client

log = logging.getLogger("nexus.mcp")
PREFIX = "mcp__"
_SAFE = re.compile(r"[^A-Za-z0-9_-]+")


def tool_name(slug: str, name: str) -> str:
    return f"{PREFIX}{slug}__{_SAFE.sub('_', name)}"[:60]


async def check(db: Database, server_id: str) -> dict[str, Any]:
    """Contact the server, store its tools and status, and notify when a healthy server stops answering."""
    async with db.session() as s:
        server = await s.get(McpServer, server_id)
    if server is None:
        return {"tools": [], "resources": [], "prompts": []}
    found: dict[str, Any] = {"tools": [], "resources": [], "prompts": []}
    try:
        found = await client.discover(server)
        status, detail = "ok", ""
    except client.McpError as exc:
        status, detail = "error", str(exc)[:300]
    async with db.session() as s:
        row = await s.get(McpServer, server_id)
        if row is None:
            return found
        if row.status == "ok" and status == "error":
            await notify(s, row.organization_id, "mcp_unhealthy", {"name": row.name}, "/mcp")
        row.status, row.detail, row.checked_at = status, detail, time.time()
        if status == "ok":
            row.tools = found["tools"]
        await s.commit()
    return {**found, "status": status, "detail": detail}


async def tools_for(session: AsyncSession, db: Database, organization_id: str) -> dict[str, ToolDef]:
    """Tools of this organization's enabled servers. They always need approval: the server is outside NEXUS."""
    rows = (
        await session.execute(
            select(McpServer).where(McpServer.organization_id == organization_id, McpServer.enabled.is_(True))
        )
    ).scalars()
    out: dict[str, ToolDef] = {}
    for server in rows:
        for tool in server.tools:
            schema = tool.get("inputSchema") or {"type": "object"}
            try:
                validator_for(schema).check_schema(schema)
            except (SchemaError, TypeError):
                continue
            name = tool_name(server.slug, str(tool.get("name", "")))
            out[name] = ToolDef(
                name,
                f"[{server.name}] {str(tool.get('description') or tool.get('name'))[:500]}",
                schema,
                _handler(db, server.id, organization_id, str(tool.get("name", ""))),
                requires_approval=True,
                risk="medium",
                timeout_s=client.TIMEOUT_S + 15,
            )
    return out


def _handler(db: Database, server_id: str, organization_id: str, remote_name: str) -> Any:
    async def call(args: dict[str, Any], _ctx: ToolContext) -> dict[str, Any]:
        async with db.session() as s:
            server = await s.get(McpServer, server_id)
        if server is None or not server.enabled or server.organization_id != organization_id:
            raise ToolError("unavailable", "That MCP server is not available.")
        try:
            result = await client.call_tool(server, remote_name, args)
        except client.McpError as exc:
            raise ToolError("mcp_failed", str(exc)) from exc
        if result["is_error"]:
            raise ToolError("mcp_tool_error", result["text"][:500] or "The tool reported an error.")
        return result

    return call
