"""FastAPI application factory for the bridge."""

from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from .api import register_routes
from .config import Settings
from .hub import Hub
from .liveview import ManagedBrowser
from .protocol import BRIDGE_VERSION


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    hub = Hub(settings)
    browser = ManagedBrowser(
        settings.cdp_url, settings.chrome_path, settings.cdp_port, settings.state_dir / "profiles" / "default"
    )
    app = FastAPI(title="NEXUS Local Browser Bridge", version=BRIDGE_VERSION)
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
    logging.getLogger("nexus.bridge").info("bridge ready state_dir=%s", settings.state_dir)
    return app
