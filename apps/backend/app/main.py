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
    routes_system,
    routes_team,
    routes_workflows,
    routes_workspaces,
)
from app.connections.bridge_client import BridgeClient
from app.connections.factory import ConnectionFactory
from app.core.config import Settings
from app.core.crypto import SecretBox
from app.core.rbac import AuthContext, Forbidden
from app.db import models
from app.db.base import Database
from app.db.migrate import upgrade_to_head
from app.events.store import EventBus, install_publisher
from app.runtimes.context import RuntimeDeps
from app.runtimes.native import NativeReActRuntime, shutdown_tasks
from app.sandbox.manager import SandboxManager
from app.services.approvals import ApprovalHub
from app.services.auth import seed_rbac
from app.services.errors import AppError
from app.services.missions import MissionBody, create_mission
from app.services.workers import WorkerPool
from app.tools.gateway import ToolGateway
from app.workflows.engine import WorkflowEngine, open_checkpointer
from app.workflows.nodes import NodeServices
from app.workforce.context import WorkforceDeps
from app.workforce.engine import WorkforceEngine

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
    repos_dir: Path
    cancel_org_runs: Any
    cancel_agent_runs: Any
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
    gateway = ToolGateway()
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
        step_timeout_s=settings.step_timeout_s,
        sandbox=sandbox,
    )
    runtime = NativeReActRuntime(deps)
    pool = WorkerPool(db, runtime, size=2, heartbeat_s=settings.worker_heartbeat_s)
    repos_dir = settings.state_dir / "repos"

    async def build(session: Any, row: Any) -> Any:
        return await factory.build(session, row)

    engine = WorkforceEngine(
        WorkforceDeps(db=db, bus=bus, approvals=approvals, build_connection=build, repos_dir=repos_dir)
    )

    async def start_mission(ctx: AuthContext, team_id: str, title: str, objective: str, auto: bool) -> str:
        body = MissionBody(team_id=team_id, title=title, objective=objective, auto_approve_plan=auto)
        async with db.session() as s:
            return (await create_mission(s, ctx, body, engine, repos_dir)).id

    workflows = WorkflowEngine(
        NodeServices(
            db=db,
            gateway=gateway,
            build_connection=build,
            start_mission=start_mission,
            step_timeout_s=settings.step_timeout_s,
            sandbox=sandbox,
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
        repos_dir,
        cancel_org,
        cancel_agent,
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
        async with open_checkpointer(settings.db_url) as checkpointer:
            container.workflows.checkpointer = checkpointer
            if start_workers:
                await container.sandbox.cleanup_leftovers()
                await container.pool.start()
                await container.workforce.recover()
                await container.workflows.recover()
            log.info("backend ready")
            try:
                yield
            finally:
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

    app = FastAPI(title="NEXUS backend", version="0.2.0", lifespan=lifespan)
    app.state.c = container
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
    ):
        app.include_router(module.router, prefix="/api/v1")
    return app
