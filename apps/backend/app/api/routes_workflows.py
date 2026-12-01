from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.services import workflows as svc
from app.workflows.definition import TEMPLATES

from .deps import Ctx, Session

router = APIRouter(tags=["workflows"])


class ValidateBody(BaseModel):
    definition: dict[str, Any]
    workflow_id: str | None = None


class PublishBody(BaseModel):
    note: str = Field(default="", max_length=300)


@router.get("/workflows")
async def list_workflows(ctx: Ctx, session: Session) -> dict[str, Any]:
    return {"workflows": [svc.view(w) for w in await svc.list_all(session, ctx)]}


@router.get("/workflow-templates")
async def templates(ctx: Ctx) -> dict[str, Any]:
    return {"templates": TEMPLATES}


@router.post("/workflows/validate")
async def validate(body: ValidateBody, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    issues, _graph, _versions = await svc.check(
        session, ctx, body.definition, request.app.state.c.gateway, body.workflow_id
    )
    return {"issues": [i.as_dict() for i in issues]}


@router.post("/workflows", status_code=201)
async def create(body: svc.WorkflowBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    return svc.view(await svc.create(session, ctx, body))


@router.get("/workflows/{workflow_id}")
async def get_workflow(workflow_id: str, ctx: Ctx, session: Session) -> dict[str, Any]:
    return await svc.detail(session, ctx, workflow_id)


@router.put("/workflows/{workflow_id}")
async def save(workflow_id: str, body: svc.SaveBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    return svc.view(await svc.save(session, ctx, workflow_id, body))


@router.delete("/workflows/{workflow_id}", status_code=204)
async def delete(workflow_id: str, ctx: Ctx, session: Session) -> None:
    await svc.delete(session, ctx, workflow_id)


@router.post("/workflows/{workflow_id}/publish", status_code=201)
async def publish(workflow_id: str, body: PublishBody, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    row = await svc.publish(session, ctx, workflow_id, body.note, request.app.state.c.gateway)
    return {"version": row.version}


@router.get("/workflows/{workflow_id}/versions/{version}")
async def get_version(workflow_id: str, version: int, ctx: Ctx, session: Session) -> dict[str, Any]:
    row = await svc.version_detail(session, ctx, workflow_id, version)
    return {"version": row.version, "note": row.note, "created_at": row.created_at, "definition": row.definition}


@router.get("/workflows/{workflow_id}/runs")
async def list_runs(workflow_id: str, ctx: Ctx, session: Session) -> dict[str, Any]:
    return {"runs": await svc.list_runs(session, ctx, workflow_id)}


@router.post("/workflows/{workflow_id}/runs", status_code=202)
async def start_run(
    workflow_id: str, body: svc.RunBody, ctx: Ctx, session: Session, request: Request
) -> dict[str, Any]:
    c = request.app.state.c
    run = await svc.start_run(session, ctx, workflow_id, body, c.gateway)
    c.workflows.kick(run.id)
    return {"run_id": run.id}


@router.get("/workflow-runs/{run_id}")
async def get_run(run_id: str, ctx: Ctx, session: Session) -> dict[str, Any]:
    run, wrun = await svc.get_run(session, ctx, run_id)
    return {"run": svc.run_view(run, wrun), "definition": wrun.definition}
