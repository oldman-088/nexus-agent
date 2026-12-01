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
from .hub import Hub
from .liveview import ManagedBrowser
from .profiles import BrowserPool
from .protocol import BRIDGE_VERSION


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    hub = Hub(settings)
    default_browser = ManagedBrowser(
        settings.cdp_url, settings.chrome_path, settings.cdp_port, settings.state_dir / "profiles" / "default"
    )
    browser = BrowserPool(default_browser, settings.state_dir, settings.chrome_path, settings.cdp_port)
    guard = ProfileGuard(hub, browser, float(os.environ.get("NEXUS_GUARD_INTERVAL_S", "30") or 0) or 0.0)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        task = asyncio.create_task(guard.run()) if guard.interval_s > 0 else None
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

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
    app.state.hub = hub
    app.state.browser = browser
    app.state.guard = guard
    logging.getLogger("nexus.bridge").info("bridge ready state_dir=%s", settings.state_dir)
    return app
