"""FastAPI application factory for the bridge."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from .api import register_routes
from .config import Settings
from .guard import ProfileGuard
from .http_transport import build_http_router
from .hub import Hub
from .liveview import ManagedBrowser
from .profiles import BrowserPool
from .protocol import BRIDGE_VERSION


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    hub = Hub(settings)
    default_browser = ManagedBrowser(
        settings.cdp_url,
        settings.chrome_path,
        settings.cdp_port,
        settings.state_dir / "profiles" / "default",
        "Default",
    )
    browser = BrowserPool(default_browser, settings.state_dir, settings.chrome_path, settings.cdp_port)
    guard = ProfileGuard(hub, browser, float(os.environ.get("NEXUS_GUARD_INTERVAL_S", "30") or 0) or 0.0)

    async def label_loop() -> None:
        while True:
            await asyncio.sleep(3)
            with contextlib.suppress(Exception):
                await browser.label_all()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        task = asyncio.create_task(guard.run()) if guard.interval_s > 0 else None
        label_task = asyncio.create_task(label_loop())
        reaper_task = asyncio.create_task(reaper_factory())
        try:
            yield
        finally:
            label_task.cancel()
            for t in (task, label_task, reaper_task):
                if t is not None:
                    t.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await t

    app = FastAPI(title="NEXUS Local Browser Bridge", version=BRIDGE_VERSION, lifespan=lifespan)
    # DNS-rebinding protection: only loopback host names are served.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.app_origins),
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        allow_credentials=False,
    )
    register_routes(app, hub, browser)
    http_router = build_http_router(hub)
    app.include_router(http_router)
    reaper_factory = http_router.reaper  # type: ignore[attr-defined]
    app.state.hub = hub
    app.state.browser = browser
    app.state.guard = guard
    logging.getLogger("nexus.bridge").info("bridge ready state_dir=%s", settings.state_dir)
    return app
