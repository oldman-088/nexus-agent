"""Application factory: wires database, bus, runtime, workers and routes."""

from __future__ import annotations

import contextlib
import logging
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api import (
    routes_agents,
    routes_auth,
    routes_chat,
    routes_connections,
    routes_platform,
    routes_system,
    routes_team,
    routes_workflows,
    routes_workspaces,
)
from app.connections.bridge_client import BridgeClient
from app.connections.factory import ConnectionFactory
from app.core.capacity import CHAT_WORKERS
from app.core.config import Settings
from app.core.crypto import SecretBox
from app.core.ratelimit import RateLimiter
from app.core.rbac import AuthContext, Forbidden
from app.db import models
from app.db.base import Database
from app.db.migrate import upgrade_to_head
from app.events.store import EventBus, install_publisher
from app.mcp.service import check as mcp_check
from app.mcp.service import tools_for
from app.memory import service as memory_service
from app.runtimes.context import RuntimeDeps
from app.runtimes.native import NativeReActRuntime, shutdown_tasks
from app.sandbox.manager import SandboxManager
from app.schedules.runner import Scheduler
from app.services import chat as chat_service
from app.services import workflows as workflow_service
from app.services.approvals import ApprovalHub
from app.services.auth import seed_rbac
from app.services.errors import AppError
from app.services.missions import MissionBody, create_mission
from app.services.missions import cancel_mission as cancel_stored_mission
from app.services.workers import WorkerPool
from app.telemetry import setup as setup_telemetry
from app.tools.browser import BROWSER_TOOL
from app.tools.gateway import TOOLS, ToolGateway
from app.tools.registry import ToolDef
from app.workflows.engine import WorkflowEngine, open_checkpointer
from app.workflows.nodes import NodeServices
from app.workforce.context import TERMINAL as MISSION_TERMINAL
from app.workforce.context import WorkforceDeps
from app.workforce.engine import WorkforceEngine
from app.workforce.recovery import RecoveryScheduler
from app.workforce.verify import SandboxVerifier

log = logging.getLogger("nexus.backend")


@dataclass
class Container:
    settings: Settings
    db: Database
    bus: EventBus
    gateway: ToolGateway
    approvals: ApprovalHub
    bridge: BridgeClient
    secrets: SecretBox
    factory: ConnectionFactory
    runtime: NativeReActRuntime
    pool: WorkerPool
    workforce: WorkforceEngine
    workflows: WorkflowEngine
    sandbox: SandboxManager
    scheduler: Scheduler
    repos_dir: Path
    cancel_org_runs: Any
    cancel_agent_runs: Any
    recovery: RecoveryScheduler
    login_failures: dict[str, deque[float]] = field(default_factory=lambda: defaultdict(lambda: deque(maxlen=10)))


async def _seed_tools(c: Container) -> None:
    async with c.db.session() as s:
        have = {t.name: t for t in (await s.execute(select(models.Tool))).scalars()}
        for t in c.gateway.all():
            row = have.get(t.name)
            if row is None:
                s.add(
                    models.Tool(
                        name=t.name,
                        description=t.description,
                        input_schema=t.input_schema,
                        requires_approval=t.requires_approval,
                        risk=t.risk,
                    )
                )
            else:
                row.description, row.input_schema, row.requires_approval, row.risk = (
                    t.description,
                    t.input_schema,
                    t.requires_approval,
                    t.risk,
                )
        await s.commit()


def build_container(settings: Settings, *, bridge: BridgeClient | None = None) -> Container:
    settings.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    install_publisher()
    bus = EventBus()
    db = Database(settings.db_url, bus)
    gateway = ToolGateway(TOOLS + ((BROWSER_TOOL,) if settings.browser_tool else ()))
    approvals = ApprovalHub(db)
    bridge = bridge or BridgeClient(settings)
    secrets = SecretBox(settings.state_dir / "secret.key")
    factory = ConnectionFactory(bridge, secrets)
    sandbox = SandboxManager(db, bus, settings.state_dir / "sandbox")
    bus.listeners.append(sandbox.on_event)
    deps = RuntimeDeps(
        db=db,
        bus=bus,
        gateway=gateway,
        approvals=approvals,
        resolve_connection=factory.for_run,
        resolve_by_id=factory.for_connection_id,
        step_timeout_s=settings.step_timeout_s,
        sandbox=sandbox,
        shared_loop_policy=settings.shared_loop_policy,
    )

    async def extra_tools(organization_id: str) -> dict[str, ToolDef]:
        async with db.session() as s:
            return await tools_for(s, db, organization_id)

    deps.extra_tools = extra_tools
    runtime = NativeReActRuntime(deps)
    pool = WorkerPool(db, runtime, size=CHAT_WORKERS, heartbeat_s=settings.worker_heartbeat_s)
    repos_dir = settings.state_dir / "repos"

    async def build(session: Any, row: Any) -> Any:
        return await factory.build(session, row)

    engine = WorkforceEngine(
        WorkforceDeps(
            db=db,
            bus=bus,
            approvals=approvals,
            build_connection=build,
            repos_dir=repos_dir,
            verifier=SandboxVerifier(sandbox),
            tools=deps,
        )
    )

    async def start_mission(ctx: AuthContext, team_id: str, title: str, objective: str, auto: bool) -> str:
        body = MissionBody(team_id=team_id, title=title, objective=objective, auto_approve_plan=auto)
        async with db.session() as s:
            return (await create_mission(s, ctx, body, engine, repos_dir)).id

    async def cancel_mission(mission_id: str) -> None:
        async with db.session() as s:
            mission = await s.get(models.Mission, mission_id)
            if mission is None or mission.status in MISSION_TERMINAL:
                return
            ctx = AuthContext(mission.created_by or "", mission.organization_id, "owner", "")
            with contextlib.suppress(AppError):  # it finished in the meantime
                await cancel_stored_mission(s, ctx, mission_id, engine)

    workflows = WorkflowEngine(
        NodeServices(
            db=db,
            gateway=gateway,
            build_connection=build,
            start_mission=start_mission,
            cancel_mission=cancel_mission,
            step_timeout_s=settings.step_timeout_s,
            sandbox=sandbox,
            extra_tools=extra_tools,
        ),
        approvals,
    )

    async def cancel_runs(org: str | None, agent: str | None) -> int:
        """Cancel live chat runs (emergency stop for an organization, or a stop for one agent)."""
        async with db.session() as s:
            stmt = select(models.Run.id).where(models.Run.status.in_(("running", "waiting_approval", "queued")))
            if org:
                stmt = stmt.where(models.Run.organization_id == org)
            if agent:
                stmt = stmt.where(models.Run.agent_id == agent)
            ids = [r for r in (await s.execute(stmt)).scalars() if r in runtime._tasks]
        for rid in ids:
            await runtime.cancel(rid)
        return len(ids)

    async def cancel_org(org: str) -> int:
        return await cancel_runs(org, None) + await workflows.cancel_org(org)

    async def cancel_agent(agent: str) -> int:
        return await cancel_runs(None, agent) + await workflows.cancel_agent(agent)

    async def launch(schedule: models.Schedule) -> str:
        """Start a scheduled target on behalf of the person who created the schedule."""
        async with db.session() as s:
            role = (
                await s.execute(
                    select(models.OrganizationMember.role).where(
                        models.OrganizationMember.organization_id == schedule.organization_id,
                        models.OrganizationMember.user_id == schedule.created_by,
                    )
                )
            ).scalar_one_or_none()
            if role is None:
                raise AppError("forbidden", "The person who created this schedule is no longer a member.", 403)
            ctx = AuthContext(schedule.created_by, schedule.organization_id, role, "")
            if schedule.target_type == "workflow":
                workflow = await workflow_service.get(s, ctx, schedule.target_id)
                body = workflow_service.RunBody(input=schedule.input, version=workflow.latest_version)
                run = await workflow_service.start_run(s, ctx, workflow.id, body, gateway)
                workflows.kick(run.id)
            else:
                conv = await chat_service.create_conversation(s, ctx, schedule.target_id, schedule.name)
                run = await chat_service.start_run(s, ctx, conv.id, schedule.input)
                pool.enqueue(run.id, run.organization_id)
            return run.id

    scheduler = Scheduler(db, launch)

    async def sweep_memory() -> None:
        async with db.session() as s:
            await memory_service.sweep(s)
            await s.commit()

    async def check_servers() -> None:
        async with db.session() as s:
            ids = list(
                (await s.execute(select(models.McpServer.id).where(models.McpServer.enabled.is_(True)))).scalars()
            )
        for server_id in ids:
            await mcp_check(db, server_id)

    scheduler.periodic = [(600.0, sweep_memory), (300.0, check_servers)]

    return Container(
        settings,
        db,
        bus,
        gateway,
        approvals,
        bridge,
        secrets,
        factory,
        runtime,
        pool,
        engine,
        workflows,
        sandbox,
        scheduler,
        repos_dir,
        cancel_org,
        cancel_agent,
        RecoveryScheduler(engine),
    )


def create_app(
    settings: Settings | None = None,
    *,
    bridge: BridgeClient | None = None,
    start_workers: bool = True,
    migrate: bool = True,
) -> FastAPI:
    settings = settings or Settings.from_env()
    container = build_container(settings, bridge=bridge)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if migrate:
            await upgrade_to_head(settings.db_url)
        await _seed_tools(container)
        async with container.db.session() as s:
            await seed_rbac(s)  # new permissions reach existing installations too
            await s.commit()
        telemetry = setup_telemetry(settings.otlp_endpoint) if settings.otlp_endpoint else None
        if telemetry:
            container.bus.listeners.append(telemetry[0])
        async with open_checkpointer(settings.db_url) as checkpointer:
            container.workflows.checkpointer = checkpointer
            if start_workers:
                await container.sandbox.cleanup_leftovers()
                await container.pool.start()
                await container.workforce.recover(auto_resume=settings.auto_resume)
                await container.workflows.recover()
                container.recovery.start()  # unknown outcomes left by the last run are picked up from the database
                container.scheduler.start()
            log.info("backend ready")
            try:
                yield
            finally:
                await container.scheduler.stop()
                await container.recovery.stop()
                await container.workflows.shutdown()
                await container.workforce.shutdown()
                tasks = shutdown_tasks(container.runtime)
                for t in tasks:
                    with contextlib.suppress(BaseException):
                        await t
                await container.pool.stop()
                await container.sandbox.shutdown()
                await container.bridge.aclose()
                await container.db.dispose()
                if telemetry:
                    telemetry[1]()

    app = FastAPI(title="NEXUS backend", version="0.2.0", lifespan=lifespan)
    app.state.c = container
    limiter = RateLimiter(settings.rate_limit_per_minute)

    @app.middleware("http")
    async def _rate_limit(request: Request, call_next: Any) -> Any:
        if request.method != "OPTIONS" and request.url.path != "/api/v1/health":
            client = request.client.host if request.client else "-"
            wait = limiter.allow(limiter.key(client, request.headers.get("authorization")))
            if wait:
                return JSONResponse(
                    status_code=429,
                    headers={"Retry-After": str(int(wait))},
                    content={"detail": {"code": "rate_limited", "message": "Too many requests. Slow down."}},
                )
        return await call_next(request)

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.app_origins),
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.exception_handler(AppError)
    async def _app_error(_r: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content={"detail": {"code": exc.code, "message": exc.message}})

    @app.exception_handler(Forbidden)
    async def _forbidden(_r: Request, exc: Forbidden) -> JSONResponse:
        return JSONResponse(
            status_code=403,
            content={"detail": {"code": "forbidden", "message": f"Missing permission: {exc.permission}"}},
        )

    for module in (
        routes_auth,
        routes_agents,
        routes_connections,
        routes_chat,
        routes_system,
        routes_team,
        routes_workflows,
        routes_workspaces,
        routes_platform,
    ):
        app.include_router(module.router, prefix="/api/v1")
    app.include_router(routes_agents.templates_router, prefix="/api/v1")
    return app
