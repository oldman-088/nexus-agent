from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core import capacity
from app.core.rbac import require
from app.db.models import Agent, AgentVersion, Mission, ProviderConnection, Team
from app.services import bus as bus_svc
from app.services import missions as svc
from app.services import report as report_svc
from app.services import squads as squads_svc
from app.services import teams as teams_svc
from app.workforce.context import MAX_WORKERS

from .deps import Ctx, Session

router = APIRouter(tags=["teams"])


class RejectBody(BaseModel):
    reason: str = Field(default="", max_length=1000)


class ApproveBody(BaseModel):
    acknowledge_excluded: bool = False  # the owner has read the list of files that were not sent to the team


class AnswerBody(BaseModel):
    answer: str = Field(max_length=2000)


class ReassignBody(BaseModel):
    agent_id: str


class EmergencyBody(BaseModel):
    engaged: bool
    reason: str = Field(default="", max_length=300)


class MessageBody(BaseModel):
    kind: str
    content: str = Field(max_length=8000)
    recipient_agent_id: str | None = None
    topic: str | None = None
    mission_id: str | None = None
    correlation_id: str | None = Field(default=None, max_length=60)
    dedup_key: str | None = Field(default=None, max_length=120)


# ------------------------------------------------------------------------------------------ teams
@router.get("/teams")
async def list_teams(ctx: Ctx, session: Session, include_temporary: bool = False) -> dict[str, Any]:
    return {"teams": await teams_svc.list_teams(session, ctx, include_temporary)}


@router.post("/teams", status_code=201)
async def create_team(body: teams_svc.TeamBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    return await teams_svc.create_team(session, ctx, body)


@router.get("/teams/{team_id}")
async def get_team(team_id: str, ctx: Ctx, session: Session) -> dict[str, Any]:
    require(ctx, "agents:read")
    return await teams_svc.team_view(session, await teams_svc.get_team(session, ctx, team_id))


@router.put("/teams/{team_id}")
async def update_team(team_id: str, body: teams_svc.TeamBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    return await teams_svc.update_team(session, ctx, team_id, body)


@router.delete("/teams/{team_id}", status_code=204)
async def delete_team(team_id: str, ctx: Ctx, session: Session) -> None:
    await teams_svc.delete_team(session, ctx, team_id)


# ------------------------------------------------------------------------------------------ missions
@router.get("/team-capacity")
async def team_capacity(ctx: Ctx) -> dict[str, int]:
    """What the machine can carry now: one browser profile's memory and how many may work at once (a suggestion)."""
    return {**await asyncio.to_thread(capacity.safe_concurrency), "max_workers": MAX_WORKERS}


@router.get("/missions")
async def list_missions(ctx: Ctx, session: Session, conversation_id: str | None = None) -> dict[str, Any]:
    return {"missions": [svc.mission_view(m) for m in await svc.list_missions(session, ctx, conversation_id)]}


@router.post("/missions", status_code=201)
async def create_mission(body: svc.MissionBody, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    c = request.app.state.c
    return svc.mission_view(await svc.create_mission(session, ctx, body, c.workforce, c.repos_dir))


@router.get("/missions/{mission_id}")
async def mission_detail(mission_id: str, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    detail = await svc.mission_detail(session, ctx, mission_id)
    detail["live"] = request.app.state.c.workforce.is_live(mission_id)
    return detail


@router.get("/missions/{mission_id}/report")
async def mission_report(mission_id: str, ctx: Ctx, session: Session) -> dict[str, Any]:
    return await report_svc.build(session, ctx, mission_id)


@router.get("/missions/{mission_id}/report.md")
async def mission_report_file(mission_id: str, ctx: Ctx, session: Session) -> Response:
    text = report_svc.markdown(await report_svc.build(session, ctx, mission_id))
    return Response(
        content=text,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="report-{mission_id}.md"'},
    )


@router.get("/missions/{mission_id}/files")
async def mission_files(mission_id: str, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    return await svc.mission_files(session, ctx, mission_id, request.app.state.c.repos_dir)


@router.get("/missions/{mission_id}/files.zip")
async def mission_archive(mission_id: str, ctx: Ctx, session: Session, request: Request) -> Response:
    data = await svc.mission_archive(session, ctx, mission_id, request.app.state.c.repos_dir)
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="mission-{mission_id}.zip"'},
    )


@router.get("/missions/{mission_id}/files/{path:path}")
async def mission_file(mission_id: str, path: str, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    return await svc.mission_file(session, ctx, mission_id, path, request.app.state.c.repos_dir)


@router.get("/missions/{mission_id}/squads")
async def mission_squads(mission_id: str, ctx: Ctx, session: Session) -> dict[str, Any]:
    return {"squads": await squads_svc.mission_squads(session, ctx, mission_id)}


@router.post("/missions/{mission_id}/approve-plan")
async def approve_plan(
    mission_id: str, ctx: Ctx, session: Session, request: Request, body: ApproveBody | None = None
) -> dict[str, Any]:
    ack = bool(body and body.acknowledge_excluded)
    return svc.mission_view(await svc.approve_plan(session, ctx, mission_id, request.app.state.c.workforce, ack))


@router.post("/missions/{mission_id}/export")
async def export_mission(mission_id: str, ctx: Ctx, session: Session) -> dict[str, str]:
    return await svc.export_mission(session, ctx, mission_id)


@router.post("/missions/{mission_id}/reject-plan")
async def reject_plan(
    mission_id: str, body: RejectBody, ctx: Ctx, session: Session, request: Request
) -> dict[str, Any]:
    return svc.mission_view(await svc.reject_plan(session, ctx, mission_id, body.reason, request.app.state.c.workforce))


@router.post("/missions/{mission_id}/answer")
async def answer(mission_id: str, body: AnswerBody, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    return svc.mission_view(
        await svc.answer_clarification(session, ctx, mission_id, body.answer, request.app.state.c.workforce)
    )


@router.post("/missions/{mission_id}/pause")
async def pause(mission_id: str, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    return svc.mission_view(await svc.pause_mission(session, ctx, mission_id, request.app.state.c.workforce))


@router.post("/missions/{mission_id}/resume")
async def resume(mission_id: str, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    return svc.mission_view(await svc.resume_mission(session, ctx, mission_id, request.app.state.c.workforce))


@router.post("/missions/{mission_id}/cancel")
async def cancel(mission_id: str, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    return svc.mission_view(await svc.cancel_mission(session, ctx, mission_id, request.app.state.c.workforce))


@router.post("/missions/{mission_id}/tasks/{task_id}/retry")
async def retry(mission_id: str, task_id: str, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    t = await svc.retry_task(session, ctx, mission_id, task_id, request.app.state.c.workforce)
    return svc.task_view(t, [])


@router.post("/missions/{mission_id}/tasks/{task_id}/reassign")
async def reassign(
    mission_id: str, task_id: str, body: ReassignBody, ctx: Ctx, session: Session, request: Request
) -> dict[str, Any]:
    t = await svc.reassign_task(session, ctx, mission_id, task_id, body.agent_id, request.app.state.c.workforce)
    return svc.task_view(t, [])


# ------------------------------------------------------------------------------------------ pull requests
@router.get("/pull-requests")
async def list_prs(
    ctx: Ctx, session: Session, mission_id: str | None = None, status: str | None = None
) -> dict[str, Any]:
    return {"pull_requests": [svc.pr_view(p) for p in await svc.list_prs(session, ctx, mission_id, status)]}


@router.get("/pull-requests/{pr_id}")
async def pr_detail(pr_id: str, ctx: Ctx, session: Session, request: Request) -> dict[str, Any]:
    return await svc.pr_detail(session, ctx, pr_id, request.app.state.c.repos_dir)


# ------------------------------------------------------------------------------------------ message bus
@router.post("/messages", status_code=201)
async def send_message(body: MessageBody, ctx: Ctx, session: Session) -> dict[str, Any]:
    msg = await bus_svc.send(
        session,
        ctx,
        org=ctx.organization_id,
        kind=body.kind,
        content=body.content,
        recipient_agent_id=body.recipient_agent_id,
        topic=body.topic,
        mission_id=body.mission_id,
        correlation_id=body.correlation_id,
        dedup_key=body.dedup_key,
    )
    return bus_svc.view(msg)


@router.get("/messages/inbox")
async def message_inbox(
    ctx: Ctx, session: Session, agent_id: str, mission_id: str | None = None, limit: int = 50
) -> dict[str, Any]:
    rows = await bus_svc.inbox(session, ctx, agent_id=agent_id, mission_id=mission_id, limit=limit)
    return {"messages": [bus_svc.view(m) for m in rows]}


@router.post("/messages/{message_id}/ack")
async def message_ack(message_id: str, ctx: Ctx, session: Session) -> dict[str, Any]:
    return bus_svc.view(await bus_svc.ack(session, ctx, message_id))


@router.get("/messages")
async def list_messages(
    ctx: Ctx,
    session: Session,
    mission_id: str | None = None,
    agent_id: str | None = None,
    topic: str | None = None,
    after: float = 0,
    limit: int = 100,
) -> dict[str, Any]:
    rows = await bus_svc.list_messages(
        session, ctx, mission_id=mission_id, agent_id=agent_id, topic=topic, after=after, limit=limit
    )
    return {"messages": [bus_svc.view(m) for m in rows]}


# ------------------------------------------------------------------------------------------ safety
@router.get("/system/emergency-stop")
async def emergency_status(ctx: Ctx, session: Session) -> dict[str, bool]:
    return {"engaged": await svc.engaged(session, ctx.organization_id)}


@router.post("/system/emergency-stop")
async def emergency(body: EmergencyBody, ctx: Ctx, session: Session, request: Request) -> dict[str, bool]:
    c = request.app.state.c
    return {"engaged": await svc.set_emergency(session, ctx, body.engaged, body.reason, c.workforce, c.cancel_org_runs)}


@router.post("/agents/{agent_id}/stop")
async def stop_agent(agent_id: str, ctx: Ctx, session: Session, request: Request) -> dict[str, int]:
    c = request.app.state.c
    return await svc.stop_agent(session, ctx, agent_id, c.workforce, c.cancel_agent_runs)


# ------------------------------------------------------------------------------------------ org map
@router.get("/org-map")
async def org_map(ctx: Ctx, session: Session) -> dict[str, Any]:
    """Teams, their members and the connection each agent uses (one graph for the org map screen)."""
    require(ctx, "agents:read")
    teams = await teams_svc.list_teams(session, ctx)
    agents = (
        (
            await session.execute(
                select(Agent).where(Agent.organization_id == ctx.organization_id, Agent.deleted_at.is_(None))
            )
        )
        .scalars()
        .all()
    )
    nodes_agents = []
    for a in agents:
        spec = (
            await session.execute(
                select(AgentVersion.spec).where(
                    AgentVersion.agent_id == a.id, AgentVersion.version == a.current_version
                )
            )
        ).scalar_one()
        nodes_agents.append(
            {
                "id": a.id,
                "name": a.name,
                "avatar_color": a.avatar_color,
                "enabled": a.enabled,
                "connection_id": spec.get("connection_id"),
                "version": a.current_version,
                "role": spec.get("role", ""),
                "goal": spec.get("goal", ""),
                "instructions": spec.get("instructions", ""),
            }
        )
    conns = (
        (
            await session.execute(
                select(ProviderConnection).where(ProviderConnection.organization_id == ctx.organization_id)
            )
        )
        .scalars()
        .all()
    )
    missions = (
        await session.execute(
            select(Mission.id, Mission.title, Mission.status, Mission.team_id).where(
                Mission.organization_id == ctx.organization_id,
                Mission.status.in_(svc.ACTIVE_STATES),
            )
        )
    ).all()
    team_ids = {t["id"] for t in teams}
    return {
        "teams": teams,
        "agents": nodes_agents,
        "connections": [{"id": c.id, "name": c.name, "kind": c.kind} for c in conns],
        "active_missions": [
            {"id": m.id, "title": m.title, "status": m.status, "team_id": m.team_id}
            for m in missions
            if m.team_id in team_ids
        ],
    }


__all__ = ["Team", "router"]
