"""Application factory: wires database, bus, runtime, workers and routes."""

from __future__ import annotations

import contextlib
import logging
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api import routes_agents, routes_auth, routes_chat, routes_connections, routes_system
from app.connections.bridge_client import BridgeClient
from app.connections.factory import ConnectionFactory
from app.core.config import Settings
from app.core.crypto import SecretBox
from app.core.rbac import Forbidden
from app.db import models
from app.db.base import Database
from app.db.migrate import upgrade_to_head
from app.events.store import EventBus, install_publisher
from app.runtimes.context import RuntimeDeps
from app.runtimes.native import NativeReActRuntime, shutdown_tasks
from app.services.approvals import ApprovalHub
from app.services.errors import AppError
from app.services.workers import WorkerPool
from app.tools.gateway import ToolGateway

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
    deps = RuntimeDeps(
        db=db,
        bus=bus,
        gateway=gateway,
        approvals=approvals,
        resolve_connection=factory.for_run,
        step_timeout_s=settings.step_timeout_s,
    )
    runtime = NativeReActRuntime(deps)
    pool = WorkerPool(db, runtime, size=2, heartbeat_s=settings.worker_heartbeat_s)
    return Container(settings, db, bus, gateway, approvals, bridge, secrets, factory, runtime, pool)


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
        if start_workers:
            await container.pool.start()
        log.info("backend ready")
        try:
            yield
        finally:
            tasks = shutdown_tasks(container.runtime)
            for t in tasks:
                with contextlib.suppress(BaseException):
                    await t
            await container.pool.stop()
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

    for module in (routes_auth, routes_agents, routes_connections, routes_chat, routes_system):
        app.include_router(module.router, prefix="/api/v1")
    return app
