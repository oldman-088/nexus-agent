"""Workflows: drafts, validation against the owner's data, immutable versions and starting runs."""

from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.core.rbac import AuthContext, require
from app.db.models import (
    Agent,
    AgentVersion,
    KnowledgeBase,
    Organization,
    Run,
    Team,
    Workflow,
    WorkflowEdge,
    WorkflowNode,
    WorkflowRun,
    WorkflowVersion,
)
from app.events.store import append_event
from app.tools.gateway import ToolGateway
from app.workflows.definition import Definition, ExpansionError, Issue, expand, subworkflow_keys, validate

from .audit import audit
from .errors import AppError, NotFound

EMPTY: Definition = {
    "schema_version": 1,
    "nodes": [{"id": "start", "type": "start", "label": "", "config": {}, "position": {"x": 0, "y": 0}}],
    "edges": [],
}
MAX_BYTES = 400_000


class WorkflowBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    definition: dict[str, Any] | None = None


class SaveBody(WorkflowBody):
    revision: int


class RunBody(BaseModel):
    input: str = Field(default="", max_length=20_000)
    version: int | None = None  # null: test run of the saved draft


def _size_ok(definition: Definition) -> None:
    if len(str(definition)) > MAX_BYTES:
        raise AppError("definition_too_large", "The workflow definition is too large.", 422)


def view(w: Workflow) -> dict[str, Any]:
    return {
        "id": w.id,
        "name": w.name,
        "description": w.description,
        "revision": w.revision,
        "latest_version": w.latest_version,
        "created_at": w.created_at,
        "updated_at": w.updated_at,
    }


async def get(session: AsyncSession, ctx: AuthContext, workflow_id: str) -> Workflow:
    require(ctx, "workflows:read")
    w = await session.get(Workflow, workflow_id)
    if w is None or w.organization_id != ctx.organization_id or w.deleted_at is not None:
        raise NotFound("Workflow")
    return w


async def list_all(session: AsyncSession, ctx: AuthContext) -> list[Workflow]:
    require(ctx, "workflows:read")
    rows = await session.execute(
        select(Workflow)
        .where(Workflow.organization_id == ctx.organization_id, Workflow.deleted_at.is_(None))
        .order_by(Workflow.updated_at.desc())
        .limit(200)
    )
    return list(rows.scalars())


async def detail(session: AsyncSession, ctx: AuthContext, workflow_id: str) -> dict[str, Any]:
    w = await get(session, ctx, workflow_id)
    versions = (
        await session.execute(
            select(WorkflowVersion).where(WorkflowVersion.workflow_id == w.id).order_by(WorkflowVersion.version.desc())
        )
    ).scalars()
    return {
        "workflow": view(w),
        "draft": w.draft,
        "versions": [{"version": v.version, "note": v.note, "created_at": v.created_at} for v in versions],
    }


async def version_detail(session: AsyncSession, ctx: AuthContext, workflow_id: str, version: int) -> WorkflowVersion:
    w = await get(session, ctx, workflow_id)
    row = (
        await session.execute(
            select(WorkflowVersion).where(WorkflowVersion.workflow_id == w.id, WorkflowVersion.version == version)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFound("Workflow version")
    return row


async def create(session: AsyncSession, ctx: AuthContext, body: WorkflowBody) -> Workflow:
    require(ctx, "workflows:write")
    draft = body.definition or EMPTY
    _size_ok(draft)
    now = time.time()
    w = Workflow(
        id=new_id("wf"),
        organization_id=ctx.organization_id,
        name=body.name.strip(),
        description=body.description.strip(),
        draft=draft,
        created_by=ctx.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(w)
    await audit(
        session, ctx.organization_id, "workflow.create", user_id=ctx.user_id, target_type="workflow", target_id=w.id
    )
    await session.commit()
    return w


async def save(session: AsyncSession, ctx: AuthContext, workflow_id: str, body: SaveBody) -> Workflow:
    """Drafts may be invalid; publishing and running may not."""
    require(ctx, "workflows:write")
    w = await get(session, ctx, workflow_id)
    draft = body.definition if body.definition is not None else w.draft
    _size_ok(draft)
    result = await session.execute(
        update(Workflow)
        .where(Workflow.id == w.id, Workflow.revision == body.revision)
        .values(
            name=body.name.strip(),
            description=body.description.strip(),
            draft=draft,
            revision=Workflow.revision + 1,
            updated_at=time.time(),
        )
        .returning(Workflow.id)
    )
    if result.scalar_one_or_none() is None:
        raise AppError("stale_draft", "Someone else saved this workflow. Reload before saving.", 409)
    await session.commit()
    await session.refresh(w)
    return w


async def delete(session: AsyncSession, ctx: AuthContext, workflow_id: str) -> None:
    """Soft delete: past runs and published versions stay readable in the history."""
    require(ctx, "workflows:write")
    w = await get(session, ctx, workflow_id)
    w.deleted_at = time.time()
    await audit(
        session, ctx.organization_id, "workflow.delete", user_id=ctx.user_id, target_type="workflow", target_id=w.id
    )
    await session.commit()


async def _children(
    session: AsyncSession, ctx: AuthContext, definition: Definition
) -> dict[tuple[str, int], Definition]:
    """Every published sub-workflow version the definition reaches (same organization only)."""
    found: dict[tuple[str, int], Definition] = {}
    todo = list(subworkflow_keys(definition))
    while todo and len(found) < 50:
        key = todo.pop()
        if key in found:
            continue
        row = (
            await session.execute(
                select(WorkflowVersion).where(
                    WorkflowVersion.organization_id == ctx.organization_id,
                    WorkflowVersion.workflow_id == key[0],
                    WorkflowVersion.version == key[1],
                )
            )
        ).scalar_one_or_none()
        if row is not None:
            found[key] = row.definition
            todo.extend(subworkflow_keys(row.definition))
    return found


async def check(
    session: AsyncSession, ctx: AuthContext, definition: Any, gateway: ToolGateway, workflow_id: str | None = None
) -> tuple[list[Issue], dict[str, Any] | None, dict[str, str]]:
    """Full validation. Returns (issues, expanded graph, pinned agent versions)."""
    require(ctx, "workflows:read")
    issues = validate(definition)
    if issues:
        return issues, None, {}
    for n in definition["nodes"]:
        if n["type"] == "subworkflow" and n["config"]["workflow_id"] == workflow_id:
            issues.append(Issue("recursive", "A workflow cannot contain itself.", n["id"]))
    try:
        graph = expand(definition, await _children(session, ctx, definition))
    except ExpansionError as exc:
        return [*issues, exc.issue], None, {}

    agent_versions: dict[str, str] = {}
    for n in graph["nodes"]:
        top = n["id"].split("/")[0]
        cfg, kind = n["config"], n["type"]
        if kind == "agent":
            agent = await session.get(Agent, cfg["agent_id"])
            if agent is None or agent.organization_id != ctx.organization_id or agent.deleted_at is not None:
                issues.append(Issue("unknown_agent", "Choose an existing agent.", top))
                continue
            version = (
                await session.execute(
                    select(AgentVersion).where(
                        AgentVersion.agent_id == agent.id, AgentVersion.version == agent.current_version
                    )
                )
            ).scalar_one()
            if not agent.enabled:
                issues.append(Issue("agent_disabled", f"{agent.name} is disabled.", top))
            if not version.spec.get("connection_id"):
                issues.append(Issue("agent_no_connection", f"{agent.name} has no connection.", top))
            agent_versions[agent.id] = version.id
        elif kind == "team":
            team = await session.get(Team, cfg["team_id"])
            if team is None or team.organization_id != ctx.organization_id:
                issues.append(Issue("unknown_team", "Choose an existing team.", top))
        elif kind == "knowledge":
            base = await session.get(KnowledgeBase, cfg["knowledge_base_id"])
            if base is None or base.organization_id != ctx.organization_id:
                issues.append(Issue("unknown_knowledge_base", "Choose an existing knowledge base.", top))
        elif kind == "tool" and gateway.get(cfg["tool"]) is None and not cfg["tool"].startswith("mcp__"):
            issues.append(Issue("unknown_tool", f"There is no tool named {cfg['tool']}.", top))
    return issues, graph, agent_versions


def _invalid(issues: list[Issue]) -> AppError:
    first = issues[0]
    where = f" ({first.node_id})" if first.node_id else ""
    return AppError("invalid_workflow", f"{len(issues)} problem(s). First{where}: {first.message}", 422)


async def publish(
    session: AsyncSession, ctx: AuthContext, workflow_id: str, note: str, gateway: ToolGateway
) -> WorkflowVersion:
    require(ctx, "workflows:write")
    w = await get(session, ctx, workflow_id)
    issues, _graph, _ = await check(session, ctx, w.draft, gateway, w.id)
    if issues:
        raise _invalid(issues)
    number = w.latest_version + 1
    row = WorkflowVersion(
        id=new_id("wfv"),
        organization_id=ctx.organization_id,
        workflow_id=w.id,
        version=number,
        definition=w.draft,
        note=note[:300],
        created_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    for n in w.draft["nodes"]:
        session.add(
            WorkflowNode(
                version_id=row.id,
                node_id=n["id"],
                organization_id=ctx.organization_id,
                type=n["type"],
                label=n.get("label", ""),
                config=n["config"],
            )
        )
    for e in w.draft["edges"]:
        session.add(
            WorkflowEdge(
                version_id=row.id,
                edge_id=e["id"],
                organization_id=ctx.organization_id,
                source=e["source"],
                target=e["target"],
                branch=e.get("branch"),
            )
        )
    w.latest_version = number
    w.updated_at = time.time()
    await audit(
        session,
        ctx.organization_id,
        "workflow.publish",
        user_id=ctx.user_id,
        target_type="workflow",
        target_id=w.id,
        details={"version": number},
    )
    await session.commit()
    return row


async def start_run(
    session: AsyncSession, ctx: AuthContext, workflow_id: str, body: RunBody, gateway: ToolGateway
) -> Run:
    require(ctx, "workflows:write")
    org = await session.get(Organization, ctx.organization_id)
    if org and (org.settings or {}).get("emergency_stop"):
        raise AppError("emergency_stop_engaged", "The emergency stop is engaged. Clear it first.", 423)
    w = await get(session, ctx, workflow_id)
    definition = (
        w.draft if body.version is None else (await version_detail(session, ctx, w.id, body.version)).definition
    )
    issues, graph, agent_versions = await check(session, ctx, definition, gateway, w.id)
    if issues or graph is None:
        raise _invalid(issues)
    run = Run(
        id=new_id("run"),
        organization_id=ctx.organization_id,
        status="queued",
        input=body.input,
        created_by=ctx.user_id,
        state={},
    )
    session.add(run)
    await session.flush()
    session.add(
        WorkflowRun(
            run_id=run.id,
            organization_id=ctx.organization_id,
            workflow_id=w.id,
            version=body.version,
            definition=definition,
            graph=graph,
            agent_versions=agent_versions,
            nodes={},
        )
    )
    await append_event(
        session,
        organization_id=ctx.organization_id,
        event_type="run.created",
        run_id=run.id,
        source_runtime="langgraph",
        payload={"input_chars": len(body.input), "workflow_id": w.id, "workflow_version": body.version},
    )
    await audit(
        session,
        ctx.organization_id,
        "workflow.run",
        user_id=ctx.user_id,
        target_type="workflow",
        target_id=w.id,
        details={"run_id": run.id, "version": body.version},
    )
    await session.commit()
    return run


def run_view(run: Run, wrun: WorkflowRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "workflow_id": wrun.workflow_id,
        "version": wrun.version,
        "status": run.status,
        "input": run.input,
        "output": run.output,
        "error": run.error,
        "nodes": wrun.nodes,
        "created_at": run.created_at,
        "finished_at": run.finished_at,
    }


async def list_runs(session: AsyncSession, ctx: AuthContext, workflow_id: str) -> list[dict[str, Any]]:
    await get(session, ctx, workflow_id)
    rows = await session.execute(
        select(Run, WorkflowRun)
        .join(WorkflowRun, WorkflowRun.run_id == Run.id)
        .where(WorkflowRun.workflow_id == workflow_id, Run.organization_id == ctx.organization_id)
        .order_by(Run.created_at.desc())
        .limit(50)
    )
    return [run_view(r, w) for r, w in rows.all()]


async def get_run(session: AsyncSession, ctx: AuthContext, run_id: str) -> tuple[Run, WorkflowRun]:
    require(ctx, "workflows:read")
    run = await session.get(Run, run_id)
    wrun = await session.get(WorkflowRun, run_id)
    if run is None or wrun is None or run.organization_id != ctx.organization_id:
        raise NotFound("Workflow run")
    return run, wrun
