"""The long-poll stand-in for the userscript WebSocket (a userscript manager cannot open one from a chat page)."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

MOCK_ORIGIN = "http://127.0.0.1:4500"

MARK = {"x-nexus-origin": MOCK_ORIGIN}


def test_a_poll_learns_at_once_that_the_bridge_closed_the_session(client: TestClient) -> None:
    # A close (revoked, bad message, ...) queues nothing, so a poll that only waited for messages learned of it when
    # its 25 s wait ran out: a revoked browser was not told for that long.
    sid = client.post("/v1/userscript/http/open", headers=MARK).json()["sid"]
    client.post(f"/v1/userscript/http/{sid}/send", headers=MARK, content="not json")
    closed = None
    started = time.monotonic()
    while closed is None and time.monotonic() - started < 40:
        closed = client.get(f"/v1/userscript/http/{sid}/poll", headers=MARK).json()["closed"]
    assert closed is not None and closed["code"] >= 4000
    assert time.monotonic() - started < 10


def test_a_message_for_a_closed_session_is_refused_not_silently_dropped(client) -> None:  # type: ignore[no-untyped-def]
    sid = client.post("/v1/userscript/http/open", headers=MARK).json()["sid"]
    client.post(f"/v1/userscript/http/{sid}/close", headers=MARK)

    answer = client.post(f"/v1/userscript/http/{sid}/send", headers=MARK, content="{}")

    assert answer.status_code == 410
