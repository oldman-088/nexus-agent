from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from nexus_bridge.app import create_app
from nexus_bridge.config import Settings
from nexus_bridge.hub import Hub
from starlette.testclient import WebSocketTestSession

MOCK_ORIGIN = "http://127.0.0.1:4500"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    bundle = tmp_path / "nexus.body.js"
    bundle.write_text("// nexus-userscript-version: 0.3.0\n(function(){var u='__NEXUS_BRIDGE_WS_URL__';})();\n")
    return Settings(
        state_dir=tmp_path / "state",
        userscript_bundle=bundle,
        min_script_version="0.2.0",
        heartbeat_interval_ms=2000,
        default_request_timeout_ms=5000,
        default_command_timeout_ms=3000,
        resume_grace_s=0.0,  # a dropped page ends its request at once, unless a test asks for a grace period
    )


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        c.headers["Authorization"] = f"Bearer {app.state.hub.api_token}"
        yield c


def hub_of(client: TestClient) -> Hub:
    hub: Hub = client.app.state.hub  # type: ignore[attr-defined]
    return hub


def hello(tab_key: str = "tabkey0001", **extra: Any) -> dict[str, Any]:
    msg: dict[str, Any] = {
        "type": "hello",
        "script_version": "0.3.0",
        "page_origin": MOCK_ORIGIN,
        "page_url": MOCK_ORIGIN + "/chat",
        "page_title": "Mock",
        "tab_key": tab_key,
    }
    msg.update(extra)
    return msg


def open_page(client: TestClient, origin: str = MOCK_ORIGIN) -> WebSocketTestSession:
    return client.websocket_connect("ws://127.0.0.1/v1/userscript", headers={"origin": origin})


def pair(client: TestClient) -> tuple[str, str]:
    code = client.post("/v1/pairing/code").json()["code"]
    with open_page(client) as ws:
        ws.send_json(hello("pairingtab1"))
        assert ws.receive_json()["type"] == "pairing_required"
        ws.send_json({"type": "pair", "code": code, "device_name": "Test"})
        paired = ws.receive_json()
        assert paired["type"] == "paired"
        return str(paired["device_id"]), str(paired["credential"])


def connect_tab(
    client: TestClient, device_id: str, credential: str, tab_key: str = "tabkey0001"
) -> tuple[Any, dict[str, Any]]:
    ctx = open_page(client)
    ws = ctx.__enter__()
    ws.send_json(hello(tab_key, device_id=device_id, credential=credential))
    welcome = ws.receive_json()
    assert welcome["type"] == "welcome", welcome
    return (ctx, ws), welcome


def recv_until(ws: Any, kind: str, limit: int = 20) -> dict[str, Any]:
    for _ in range(limit):
        msg: dict[str, Any] = ws.receive_json()
        if msg["type"] == kind:
            return msg
    raise AssertionError(f"no {kind} message")


def dumps(data: Any) -> str:
    return json.dumps(data)
