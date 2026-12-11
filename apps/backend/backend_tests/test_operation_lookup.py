"""The browser connection can ask what became of a request without sending it again.

The bridge is a fake HTTP transport; every request it receives is recorded, so "nothing was sent" is checked."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from app.connections.bridge_client import BridgeClient
from app.connections.browser import BrowserSessionConnection
from app.core.config import Settings


def connection(answer: Any, seen: list[tuple[str, str]]) -> BrowserSessionConnection:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.params.get("key", "")))
        if isinstance(answer, type):
            raise answer("failed", request=request)
        if isinstance(answer, int):
            return httpx.Response(answer, json={"detail": "Not Found"})
        return httpx.Response(200, json=answer)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://127.0.0.1:8765")
    bridge = BridgeClient(Settings(bridge_token="t"), client=client)
    return BrowserSessionConnection("c", bridge, "tab", "adapter")


def record(status: str, **extra: Any) -> dict[str, Any]:
    return {"found": True, "epoch": "e1", "status": status, "dispatched": True, "content": "", "error": None, **extra}


@pytest.mark.parametrize(
    ("answer", "state"),
    [
        (record("completed", content="done"), "completed"),
        (record("running"), "pending"),
        (record("queued", dispatched=False), "pending"),
        (record("failed", error={"code": "PROVIDER_ERROR"}), "failed"),
        (record("failed", error={"code": "UNCERTAIN_SUBMISSION"}), "unknown"),
        (record("uncertain"), "unknown"),
        (record("cancelled", dispatched=False), "failed"),  # it never reached the page
        (record("cancelled"), "unknown"),  # the page had it: cancelling does not unsend it
        ({"found": False, "epoch": "e1"}, "absent"),
        (404, "unsupported"),  # an older bridge
        (500, "unreachable"),
        (httpx.ConnectError, "unreachable"),
        (httpx.ReadTimeout, "unreachable"),
    ],
)
async def test_the_bridges_record_is_read_and_nothing_is_sent(answer: Any, state: str) -> None:
    seen: list[tuple[str, str]] = []
    out = await connection(answer, seen).lookup("mis_1:task_1:1")
    assert out.state == state
    assert seen == [("GET", "mis_1:task_1:1")]
    if state == "completed":
        assert out.content == "done" and out.epoch == "e1"
