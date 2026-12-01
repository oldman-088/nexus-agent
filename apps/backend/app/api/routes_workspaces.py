"""Read-only access to a run's workspace, its artifacts and the sandbox status."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.core.rbac import require
from app.db.models import Artifact, Run, Workspace
from app.sandbox.mirror import MirrorError
from app.services.errors import NotFound

from .deps import Ctx, Session

router = APIRouter(tags=["workspaces"])


async def _workspace(session: Session, ctx: Ctx, run_id: str) -> tuple[Workspace, Run]:
    require(ctx, "runs:read")
    row = await session.get(Workspace, run_id)
    run = await session.get(Run, run_id)
    if row is None or run is None or row.organization_id != ctx.organization_id:
        raise NotFound("Workspace")
    return row, run


def _artifact_view(a: Artifact) -> dict[str, Any]:
    return {
        "id": a.id,
        "run_id": a.run_id,
        "path": a.path,
        "name": a.name,
        "size": a.size,
        "sha256": a.sha256,
        "content_type": a.content_type,
        "created_at": a.created_at,
    }


@router.get("/system/sandbox")
async def sandbox_status(ctx: Ctx, request: Request) -> dict[str, Any]:
    require(ctx, "runs:read")
    return await request.app.state.c.sandbox.status()  # type: ignore[no-any-return]


@router.get("/workspaces")
async def list_workspaces(ctx: Ctx, session: Session) -> dict[str, Any]:
    require(ctx, "runs:read")
    rows = await session.execute(
        select(Workspace, Run)
        .join(Run, Run.id == Workspace.run_id)
        .where(Workspace.organization_id == ctx.organization_id)
        .order_by(Workspace.updated_at.desc())
        .limit(100)
    )
    return {
        "workspaces": [
            {
                "run_id": w.run_id,
                "agent_id": r.agent_id,
                "status": r.status,
                "input": r.input[:200],
                "updated_at": w.updated_at,
            }
            for w, r in rows.all()
        ]
    }


@router.get("/workspaces/{run_id}")
async def get_workspace(run_id: str, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    row, run = await _workspace(session, ctx, run_id)
    artifacts = (
        await session.execute(select(Artifact).where(Artifact.run_id == run_id).order_by(Artifact.created_at))
    ).scalars()
    git = row.git or {}
    return {
        "run_id": run_id,
        "agent_id": run.agent_id,
        "status": run.status,
        "terminal": row.terminal,
        "todos": row.todos,
        "git": {
            "branch": git.get("branch", ""),
            "commits": git.get("commits", []),
            "status": git.get("status", []),
            "diff": git.get("diff", ""),
            "history": git.get("history", ""),
        },
        "files": request.app.state.c.sandbox.listing(run_id),
        "artifacts": [_artifact_view(a) for a in artifacts],
        "updated_at": row.updated_at,
    }


@router.get("/workspaces/{run_id}/file")
async def get_file(run_id: str, path: str, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    await _workspace(session, ctx, run_id)
    manager = request.app.state.c.sandbox
    try:
        from app.sandbox import mirror

        data, size = mirror.read(manager.files_dir(run_id), path)
    except MirrorError as exc:
        raise NotFound("File") from exc
    binary = b"\0" in data[:8000]
    return {
        "path": path,
        "size": size,
        "binary": binary,
        "content": "" if binary else data.decode("utf-8", "replace"),
        "truncated": size > len(data),
    }


@router.get("/artifacts/{artifact_id}/content")
async def artifact_content(artifact_id: str, ctx: Ctx, session: Session, request: Request) -> FileResponse:
    require(ctx, "runs:read")
    a = await session.get(Artifact, artifact_id)
    if a is None or a.organization_id != ctx.organization_id:
        raise NotFound("Artifact")
    path = request.app.state.c.sandbox.artifact_path(a.id)
    if not path.is_file():
        raise NotFound("Artifact")
    # Always a download of opaque bytes: agent-made HTML or SVG is never rendered by this origin.
    return FileResponse(
        path,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(a.name)}",
            "X-Content-Type-Options": "nosniff",
        },
    )
