"""Memory, knowledge, MCP, schedules, notifications and metrics."""

from __future__ import annotations

import time
from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import and_, delete, func, or_, select, update

from app.analytics import service as analytics
from app.core.ids import new_id
from app.core.rbac import AuthContext, require
from app.db.models import (
    Agent,
    Chunk,
    Conversation,
    Document,
    KnowledgeBase,
    McpServer,
    Memory,
    Notification,
    Organization,
    ProviderConnection,
    Schedule,
    ScheduleRun,
    Team,
    Workflow,
)
from app.knowledge import service as knowledge
from app.mcp import client as mcp_client
from app.mcp import service as mcp_service
from app.memory import service as memory
from app.memory.embeddings import EmbeddingError
from app.schedules.timing import TimingError, check, next_after
from app.services.audit import audit
from app.services.errors import AppError, NotFound

from .deps import Ctx, Session

router = APIRouter(tags=["platform"])


async def _owned(session: Session, ctx: AuthContext, model: Any, row_id: str, what: str) -> Any:
    row = await session.get(model, row_id)
    if row is None or row.organization_id != ctx.organization_id:
        raise NotFound(what)
    return row


async def _audit(session: Session, ctx: AuthContext, action: str, target: str, target_id: str) -> None:
    await audit(session, ctx.organization_id, action, user_id=ctx.user_id, target_type=target, target_id=target_id)


# ------------------------------------------------------------------------------------------ memory
class MemoryBody(BaseModel):
    scope: Literal["conversation", "agent", "team", "user", "organization"]
    scope_id: str | None = None
    content: str = Field(min_length=1, max_length=4000)


class MemoryEdit(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


class MemorySearch(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    scope: Literal["conversation", "agent", "team", "user", "organization"]
    scope_id: str | None = None


class SettingsBody(BaseModel):
    retention_days: dict[Literal["conversation", "agent", "team", "user", "organization"], int | None] = Field(
        default_factory=dict
    )
    embedding_connection_id: str | None = None
    embedding_model: str = Field(default="", max_length=120)


def _visible(ctx: AuthContext) -> Any:
    """Organization, agent and team memory belong to the organization; personal memory only to its person."""
    mine = select(Conversation.id).where(Conversation.created_by == ctx.user_id)
    return and_(
        Memory.organization_id == ctx.organization_id,
        or_(
            Memory.scope.in_(("organization", "agent", "team")),
            and_(Memory.scope == "user", Memory.scope_id == ctx.user_id),
            and_(Memory.scope == "conversation", Memory.scope_id.in_(mine)),
        ),
    )


async def _scope_id(session: Session, ctx: AuthContext, scope: str, scope_id: str | None) -> str:
    """Resolve and authorize the target of a scope."""
    if scope == "organization":
        return ctx.organization_id
    if scope == "user":
        return ctx.user_id
    model: Any = {"agent": Agent, "team": Team, "conversation": Conversation}[scope]
    row = await _owned(session, ctx, model, scope_id or "", scope.capitalize())
    if scope == "conversation" and row.created_by != ctx.user_id:
        raise NotFound("Conversation")
    return str(row.id)


def _may_write(ctx: AuthContext, scope: str) -> None:
    require(ctx, "settings:write" if scope == "organization" else "agents:write")


def _memory_view(m: Memory) -> dict[str, Any]:
    return {
        "id": m.id,
        "scope": m.scope,
        "scope_id": m.scope_id,
        "content": m.content,
        "source": m.source,
        "embedder": m.embedder,
        "created_at": m.created_at,
        "expires_at": m.expires_at,
    }


@router.get("/memories")
async def list_memories(ctx: Ctx, session: Session, scope: str | None = None) -> dict[str, Any]:
    require(ctx, "agents:read")
    stmt = select(Memory).where(_visible(ctx), or_(Memory.expires_at.is_(None), Memory.expires_at > time.time()))
    if scope:
        stmt = stmt.where(Memory.scope == scope)
    rows = (await session.execute(stmt.order_by(Memory.updated_at.desc()).limit(200))).scalars()
    return {"memories": [_memory_view(m) for m in rows]}


@router.post("/memories", status_code=201)
async def add_memory(body: MemoryBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    _may_write(ctx, body.scope)
    target = await _scope_id(session, ctx, body.scope, body.scope_id)
    try:
        row = await memory.add(session, ctx.organization_id, body.scope, target, body.content, "owner")
    except EmbeddingError as exc:
        raise AppError("embedding_failed", str(exc), 502) from exc
    await _audit(session, ctx, "memory.create", "memory", row.id)
    await session.commit()
    return _memory_view(row)


async def _my_memory(session: Session, ctx: AuthContext, memory_id: str) -> Memory:
    row = (await session.execute(select(Memory).where(Memory.id == memory_id, _visible(ctx)))).scalar_one_or_none()
    if row is None:
        raise NotFound("Memory")
    return row


@router.put("/memories/{memory_id}")
async def edit_memory(memory_id: str, body: MemoryEdit, ctx: Ctx, session: Session) -> dict[str, Any]:
    require(ctx, "agents:read")
    row = await _my_memory(session, ctx, memory_id)
    _may_write(ctx, row.scope)
    embedder = await memory.embedder_for(session, ctx.organization_id)
    try:
        row.embedding = (await embedder.embed([body.content]))[0]
    except EmbeddingError as exc:
        raise AppError("embedding_failed", str(exc), 502) from exc
    row.content, row.embedder, row.updated_at = body.content, embedder.name, time.time()
    await _audit(session, ctx, "memory.update", "memory", row.id)
    await session.commit()
    return _memory_view(row)


@router.delete("/memories/{memory_id}", status_code=204)
async def delete_memory(memory_id: str, ctx: Ctx, session: Session) -> None:
    require(ctx, "agents:read")
    row = await _my_memory(session, ctx, memory_id)
    _may_write(ctx, row.scope)
    await _audit(session, ctx, "memory.delete", "memory", row.id)
    await session.delete(row)
    await session.commit()


@router.post("/memories/search")
async def search_memories(body: MemorySearch, ctx: Ctx, session: Session) -> dict[str, Any]:
    require(ctx, "agents:read")
    target = await _scope_id(session, ctx, body.scope, body.scope_id)
    try:
        found = await memory.search(session, ctx.organization_id, [(body.scope, target)], body.query, 20)
    except EmbeddingError as exc:
        raise AppError("embedding_failed", str(exc), 502) from exc
    return {"results": [{**_memory_view(m), "score": round(x, 3)} for x, m in found]}


@router.get("/memory-settings")
async def get_memory_settings(ctx: Ctx, session: Session) -> dict[str, Any]:
    require(ctx, "agents:read")
    org = await session.get(Organization, ctx.organization_id)
    assert org is not None
    choice = (org.settings or {}).get("embeddings") or {}
    return {
        "retention_days": (org.settings or {}).get("memory_retention_days") or {},
        "embedding_connection_id": choice.get("connection_id"),
        "embedding_model": choice.get("model", ""),
        "embedder": (await memory.embedder_for(session, ctx.organization_id)).name,
    }


@router.put("/memory-settings")
async def put_memory_settings(body: SettingsBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    require(ctx, "settings:write")
    if body.embedding_connection_id:
        row = await _owned(session, ctx, ProviderConnection, body.embedding_connection_id, "Connection")
        if row.kind != "local" or not body.embedding_model:
            raise AppError("invalid_embeddings", "Choose a local connection and name an embedding model.", 422)
    if any(v is not None and not 1 <= v <= 3650 for v in body.retention_days.values()):
        raise AppError("invalid_retention", "Retention is between 1 and 3650 days.", 422)
    org = await session.get(Organization, ctx.organization_id)
    assert org is not None
    org.settings = {
        **(org.settings or {}),
        "memory_retention_days": {k: v for k, v in body.retention_days.items() if v},
        "embeddings": {"connection_id": body.embedding_connection_id, "model": body.embedding_model},
    }
    await _audit(session, ctx, "memory.settings", "organization", org.id)
    await session.commit()
    return await get_memory_settings(ctx, session)


# ------------------------------------------------------------------------------------------ knowledge
class BaseBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)


class DocumentBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=knowledge.MAX_DOCUMENT_CHARS)


class QueryBody(BaseModel):
    query: str = Field(min_length=1, max_length=500)


@router.get("/knowledge-bases")
async def list_bases(ctx: Ctx, session: Session) -> dict[str, Any]:
    require(ctx, "agents:read")
    rows = await session.execute(
        select(KnowledgeBase, func.count(Document.id))
        .outerjoin(Document, Document.knowledge_base_id == KnowledgeBase.id)
        .where(KnowledgeBase.organization_id == ctx.organization_id)
        .group_by(KnowledgeBase.id)
        .order_by(KnowledgeBase.created_at.desc())
    )
    return {
        "knowledge_bases": [
            {"id": b.id, "name": b.name, "description": b.description, "documents": n} for b, n in rows.all()
        ]
    }


@router.post("/knowledge-bases", status_code=201)
async def create_base(body: BaseBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    require(ctx, "agents:write")
    row = KnowledgeBase(
        id=new_id("kb"), organization_id=ctx.organization_id, name=body.name, description=body.description
    )
    session.add(row)
    await _audit(session, ctx, "knowledge.create", "knowledge_base", row.id)
    await session.commit()
    return {"id": row.id, "name": row.name, "description": row.description, "documents": 0}


@router.delete("/knowledge-bases/{base_id}", status_code=204)
async def delete_base(base_id: str, ctx: Ctx, session: Session) -> None:
    require(ctx, "agents:write")
    row = await _owned(session, ctx, KnowledgeBase, base_id, "Knowledge base")
    await _audit(session, ctx, "knowledge.delete", "knowledge_base", row.id)
    await session.delete(row)
    await session.commit()


@router.get("/knowledge-bases/{base_id}/documents")
async def list_documents(base_id: str, ctx: Ctx, session: Session) -> dict[str, Any]:
    require(ctx, "agents:read")
    await _owned(session, ctx, KnowledgeBase, base_id, "Knowledge base")
    rows = (
        await session.execute(
            select(Document).where(Document.knowledge_base_id == base_id).order_by(Document.created_at.desc())
        )
    ).scalars()
    return {
        "documents": [
            {"id": d.id, "name": d.name, "chars": d.chars, "chunks": d.chunk_count, "created_at": d.created_at}
            for d in rows
        ]
    }


@router.post("/knowledge-bases/{base_id}/documents", status_code=201)
async def add_document(base_id: str, body: DocumentBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    require(ctx, "agents:write")
    base = await _owned(session, ctx, KnowledgeBase, base_id, "Knowledge base")
    if "\0" in body.text or not body.text.strip():
        raise AppError("not_text", "Only text documents are supported.", 422)
    try:
        doc = await knowledge.add_document(session, base, body.name, body.text)
    except EmbeddingError as exc:
        raise AppError("embedding_failed", str(exc), 502) from exc
    await _audit(session, ctx, "knowledge.document.add", "document", doc.id)
    await session.commit()
    return {"id": doc.id, "chunks": doc.chunk_count}


@router.get("/documents/{document_id}/chunks")
async def document_chunks(document_id: str, ctx: Ctx, session: Session) -> dict[str, Any]:
    require(ctx, "agents:read")
    await _owned(session, ctx, Document, document_id, "Document")
    rows = (
        await session.execute(select(Chunk).where(Chunk.document_id == document_id).order_by(Chunk.position))
    ).scalars()
    return {"chunks": [{"chunk": c.position + 1, "text": c.content} for c in rows]}


@router.delete("/documents/{document_id}", status_code=204)
async def delete_document(document_id: str, ctx: Ctx, session: Session) -> None:
    require(ctx, "agents:write")
    doc = await _owned(session, ctx, Document, document_id, "Document")
    await session.execute(delete(Chunk).where(Chunk.document_id == doc.id))
    await _audit(session, ctx, "knowledge.document.delete", "document", doc.id)
    await session.delete(doc)
    await session.commit()


@router.post("/knowledge-bases/{base_id}/search")
async def search_base(base_id: str, body: QueryBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    require(ctx, "agents:read")
    await _owned(session, ctx, KnowledgeBase, base_id, "Knowledge base")
    try:
        return {"results": await knowledge.search(session, ctx.organization_id, [base_id], body.query)}
    except EmbeddingError as exc:
        raise AppError("embedding_failed", str(exc), 502) from exc


# ------------------------------------------------------------------------------------------ MCP
class ServerBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str = Field(pattern=r"^[a-z][a-z0-9_]{0,19}$")
    transport: Literal["http", "stdio"]
    url: str = Field(default="", max_length=500)
    code: str = Field(default="", max_length=50_000)


class CallBody(BaseModel):
    name: str = Field(max_length=200)
    arguments: dict[str, Any] = Field(default_factory=dict)


class ResourceBody(BaseModel):
    uri: str = Field(max_length=1000)


def _server_view(s: McpServer) -> dict[str, Any]:
    return {
        "id": s.id,
        "name": s.name,
        "slug": s.slug,
        "transport": s.transport,
        "url": s.url,
        "enabled": s.enabled,
        "status": s.status,
        "detail": s.detail,
        "checked_at": s.checked_at,
        "tools": [
            {
                "name": str(t.get("name")),
                "registry_name": mcp_service.tool_name(s.slug, str(t.get("name"))),
                "description": str(t.get("description") or ""),
                "input_schema": t.get("inputSchema") or {},
            }
            for t in s.tools
        ],
    }


@router.get("/mcp/servers")
async def list_servers(ctx: Ctx, session: Session) -> dict[str, Any]:
    require(ctx, "agents:read")
    rows = (
        await session.execute(
            select(McpServer).where(McpServer.organization_id == ctx.organization_id).order_by(McpServer.name)
        )
    ).scalars()
    return {"servers": [_server_view(s) for s in rows]}


@router.post("/mcp/servers", status_code=201)
async def create_server(body: ServerBody, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    require(ctx, "connections:write")
    if body.transport == "http" and not body.url.startswith(("http://", "https://")):
        raise AppError("invalid_url", "Give the server's http(s) URL.", 422)
    if body.transport == "stdio" and not body.code.strip():
        raise AppError("code_required", "Give the Python program of the server.", 422)
    taken = await session.execute(
        select(McpServer.id).where(McpServer.organization_id == ctx.organization_id, McpServer.slug == body.slug)
    )
    if taken.first():
        raise AppError("slug_taken", "Another server uses this short name.", 409)
    row = McpServer(id=new_id("mcp"), organization_id=ctx.organization_id, **body.model_dump())
    session.add(row)
    await _audit(session, ctx, "mcp.server.create", "mcp_server", row.id)
    await session.commit()
    await mcp_service.check(request.app.state.c.db, row.id)
    await session.refresh(row)
    return _server_view(row)


@router.post("/mcp/servers/{server_id}/check")
async def check_server(server_id: str, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    require(ctx, "connections:write")
    row = await _owned(session, ctx, McpServer, server_id, "MCP server")
    found = await mcp_service.check(request.app.state.c.db, row.id)
    await session.refresh(row)
    return {"server": _server_view(row), "resources": found["resources"], "prompts": found["prompts"]}


@router.post("/mcp/servers/{server_id}/toggle")
async def toggle_server(server_id: str, ctx: Ctx, session: Session) -> dict[str, Any]:
    require(ctx, "connections:write")
    row = await _owned(session, ctx, McpServer, server_id, "MCP server")
    row.enabled = not row.enabled
    await _audit(session, ctx, "mcp.server.toggle", "mcp_server", row.id)
    await session.commit()
    return _server_view(row)


@router.delete("/mcp/servers/{server_id}", status_code=204)
async def delete_server(server_id: str, ctx: Ctx, session: Session) -> None:
    require(ctx, "connections:write")
    row = await _owned(session, ctx, McpServer, server_id, "MCP server")
    await _audit(session, ctx, "mcp.server.delete", "mcp_server", row.id)
    await session.delete(row)
    await session.commit()


async def _playground(session: Session, ctx: AuthContext, server_id: str, action: str) -> McpServer:
    """The playground talks to the server directly, so it is limited to those who may manage servers."""
    require(ctx, "connections:write")
    row: McpServer = await _owned(session, ctx, McpServer, server_id, "MCP server")
    await _audit(session, ctx, f"mcp.playground.{action}", "mcp_server", row.id)
    await session.commit()
    return row


@router.post("/mcp/servers/{server_id}/call")
async def playground_call(server_id: str, body: CallBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    row = await _playground(session, ctx, server_id, "call")
    try:
        return await mcp_client.call_tool(row, body.name, body.arguments)
    except mcp_client.McpError as exc:
        raise AppError("mcp_failed", str(exc), 502) from exc


@router.post("/mcp/servers/{server_id}/resource")
async def playground_resource(server_id: str, body: ResourceBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    row = await _playground(session, ctx, server_id, "resource")
    try:
        return {"text": await mcp_client.read_resource(row, body.uri)}
    except mcp_client.McpError as exc:
        raise AppError("mcp_failed", str(exc), 502) from exc


@router.post("/mcp/servers/{server_id}/prompt")
async def playground_prompt(server_id: str, body: CallBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    row = await _playground(session, ctx, server_id, "prompt")
    try:
        arguments = {k: str(v) for k, v in body.arguments.items()}
        return {"text": await mcp_client.get_prompt(row, body.name, arguments)}
    except mcp_client.McpError as exc:
        raise AppError("mcp_failed", str(exc), 502) from exc


# ------------------------------------------------------------------------------------------ schedules
class ScheduleBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["once", "interval", "cron"]
    cron: str = Field(default="", max_length=120)
    interval_s: int = Field(default=0, ge=0, le=366 * 86400)
    timezone: str = Field(default="UTC", max_length=60)
    start_at: float | None = None
    end_at: float | None = None
    max_runs: int | None = Field(default=None, ge=1, le=100_000)
    retry_max: int = Field(default=0, ge=0, le=10)
    retry_delay_s: int = Field(default=60, ge=1, le=86400)
    notify_on_failure: bool = True
    target_type: Literal["agent", "workflow"]
    target_id: str
    input: str = Field(default="", max_length=20_000)


def _schedule_view(s: Schedule) -> dict[str, Any]:
    keys = ScheduleBody.model_fields
    return {
        **{k: getattr(s, k) for k in keys},
        "id": s.id,
        "enabled": s.enabled,
        "run_count": s.run_count,
        "next_run_at": s.next_run_at,
    }


def _next(s: Any, after: float) -> float | None:
    return next_after(s.kind, s.cron, s.interval_s, s.timezone, s.start_at, s.end_at, after)


@router.get("/schedules")
async def list_schedules(ctx: Ctx, session: Session) -> dict[str, Any]:
    require(ctx, "runs:read")
    rows = (
        await session.execute(
            select(Schedule).where(Schedule.organization_id == ctx.organization_id).order_by(Schedule.created_at)
        )
    ).scalars()
    return {"schedules": [_schedule_view(s) for s in rows]}


@router.post("/schedules", status_code=201)
async def create_schedule(body: ScheduleBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    require(ctx, "workflows:write")
    require(ctx, "chat:use")
    try:
        check(body.kind, body.cron, body.interval_s, body.start_at, body.timezone)
    except TimingError as exc:
        raise AppError("invalid_timing", str(exc), 422) from exc
    model: Any = Agent if body.target_type == "agent" else Workflow
    target = await _owned(session, ctx, model, body.target_id, body.target_type.capitalize())
    if body.target_type == "workflow" and not target.latest_version:
        raise AppError("not_published", "Publish the workflow before scheduling it.", 422)
    if body.target_type == "agent" and not body.input.strip():
        raise AppError("input_required", "Write the message the agent receives.", 422)
    row = Schedule(id=new_id("sch"), organization_id=ctx.organization_id, created_by=ctx.user_id, **body.model_dump())
    row.next_run_at = _next(row, time.time())
    if row.next_run_at is None:
        raise AppError("never_runs", "This schedule would never run.", 422)
    session.add(row)
    await _audit(session, ctx, "schedule.create", "schedule", row.id)
    await session.commit()
    return _schedule_view(row)


@router.post("/schedules/{schedule_id}/toggle")
async def toggle_schedule(schedule_id: str, ctx: Ctx, session: Session) -> dict[str, Any]:
    require(ctx, "workflows:write")
    row = await _owned(session, ctx, Schedule, schedule_id, "Schedule")
    if row.enabled:
        row.enabled, row.next_run_at = False, None
    else:
        following = _next(row, time.time())
        if following is None or (row.max_runs is not None and row.run_count >= row.max_runs):
            raise AppError("never_runs", "This schedule has no run left.", 409)
        row.enabled, row.next_run_at = True, following
    await _audit(session, ctx, "schedule.toggle", "schedule", row.id)
    await session.commit()
    return _schedule_view(row)


@router.delete("/schedules/{schedule_id}", status_code=204)
async def delete_schedule(schedule_id: str, ctx: Ctx, session: Session) -> None:
    require(ctx, "workflows:write")
    row = await _owned(session, ctx, Schedule, schedule_id, "Schedule")
    await session.execute(delete(ScheduleRun).where(ScheduleRun.schedule_id == row.id))
    await _audit(session, ctx, "schedule.delete", "schedule", row.id)
    await session.delete(row)
    await session.commit()


@router.get("/schedule-calendar")
async def calendar(ctx: Ctx, session: Session, start: float, end: float) -> dict[str, Any]:
    """Planned occurrences (computed) and past attempts (recorded) between two instants."""
    require(ctx, "runs:read")
    end = min(end, start + 45 * 86400)
    items: list[dict[str, Any]] = []
    rows = (await session.execute(select(Schedule).where(Schedule.organization_id == ctx.organization_id))).scalars()
    names: dict[str, str] = {}
    for s in rows:
        names[s.id] = s.name
        at, left = s.next_run_at if s.enabled else None, None if s.max_runs is None else s.max_runs - s.run_count
        count = 0
        while at is not None and at < end and count < 200 and (left is None or count < left):
            if at >= start:
                items.append({"schedule_id": s.id, "name": s.name, "at": at, "status": "planned", "run_id": None})
            count += 1
            at = None if s.kind == "once" else _next(s, at)
    done = (
        await session.execute(
            select(ScheduleRun)
            .where(
                ScheduleRun.organization_id == ctx.organization_id,
                ScheduleRun.due_at >= start,
                ScheduleRun.due_at < end,
            )
            .limit(1000)
        )
    ).scalars()
    items += [
        {
            "schedule_id": r.schedule_id,
            "name": names.get(r.schedule_id, ""),
            "at": r.due_at,
            "status": r.status,
            "run_id": r.run_id,
        }
        for r in done
    ]
    return {"items": sorted(items, key=lambda x: x["at"])}


# ------------------------------------------------------------------------------------------ notifications, metrics
@router.get("/notifications")
async def notifications(ctx: Ctx, session: Session) -> dict[str, Any]:
    require(ctx, "runs:read")
    rows = (
        await session.execute(
            select(Notification)
            .where(Notification.organization_id == ctx.organization_id)
            .order_by(Notification.created_at.desc())
            .limit(50)
        )
    ).scalars()
    return {
        "notifications": [
            {
                "id": n.id,
                "kind": n.kind,
                "params": n.params,
                "link": n.link,
                "read": n.read_at is not None,
                "created_at": n.created_at,
            }
            for n in rows
        ]
    }


@router.post("/notifications/read", status_code=204)
async def read_notifications(ctx: Ctx, session: Session) -> None:
    require(ctx, "runs:read")
    await session.execute(
        update(Notification)
        .where(Notification.organization_id == ctx.organization_id, Notification.read_at.is_(None))
        .values(read_at=time.time())
    )
    await session.commit()


@router.get("/metrics")
async def metrics(ctx: Ctx, session: Session, request: Request, days: int = 7) -> dict[str, Any]:
    require(ctx, "runs:read")
    data = await analytics.metrics(session, ctx.organization_id, max(1, min(days, 90)))
    c = request.app.state.c
    data["queue_depth"] = c.pool.queue.qsize()
    names = await session.execute(
        select(ProviderConnection.id, ProviderConnection.name).where(
            ProviderConnection.organization_id == ctx.organization_id
        )
    )
    known = {i: n for i, n in names.all()}
    for entry in data["connections"]:
        entry["name"] = known.get(entry["connection_id"], entry["connection_id"])
    return data
