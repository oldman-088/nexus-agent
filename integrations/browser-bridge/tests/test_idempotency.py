"""Durable idempotency in the bridge (tests drive a fake page over the real websocket; no real browser)."""

from __future__ import annotations

import dataclasses
import shutil
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient
from nexus_bridge.app import create_app
from nexus_bridge.config import Settings
from nexus_bridge.idempotency import IdempotencyStore, payload_digest
from starlette.websockets import WebSocketDisconnect

from .conftest import connect_tab, hub_of, pair, recv_until
from .test_bridge import request_status, wait_for


@contextmanager
def running(settings: Settings) -> Iterator[TestClient]:
    """One life of the bridge process: the same state directory is reused by the next one."""
    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        c.headers["Authorization"] = f"Bearer {app.state.hub.api_token}"
        yield c


def crash_copy(settings: Settings, name: str) -> Settings:
    """What is on disk at this very moment, as if the process had died here (no graceful shutdown ran)."""
    target = settings.state_dir.parent / name
    shutil.copytree(settings.state_dir, target, ignore=shutil.ignore_patterns("idempotency.sqlite3*"))
    with (
        sqlite3.connect(settings.state_dir / "idempotency.sqlite3") as src,
        sqlite3.connect(target / "idempotency.sqlite3") as dst,
    ):
        src.backup(dst)
    return dataclasses.replace(settings, state_dir=target)


def post(client: TestClient, tab_id: str, text: str, key: str) -> Any:
    return client.post("/v1/requests", json={"tab_id": tab_id, "text": text, "idempotency_key": key})


def test_the_same_key_with_a_different_payload_is_refused_and_nothing_is_queued(client: TestClient) -> None:
    device_id, credential = pair(client)
    (ctx, _ws), welcome = connect_tab(client, device_id, credential)
    try:
        tab = welcome["tab_id"]
        first = post(client, tab, "write the report", "key-conflict-1")
        assert first.status_code == 202
        other = post(client, tab, "delete everything", "key-conflict-1")
        assert other.status_code == 409 and other.json()["detail"]["code"] == "idempotency_key_conflict"
        same = post(client, tab, "write the report", "key-conflict-1").json()
        assert same["duplicate"] is True and same["request"]["request_id"] == first.json()["request"]["request_id"]
        assert len(hub_of(client).requests) == 1  # only the first one ever existed
        cmd = {"name": "submit", "args": {"text": "go"}, "idempotency_key": "key-conflict-2"}
        assert client.post(f"/v1/tabs/{tab}/commands", json=cmd).status_code == 202
        changed = client.post(f"/v1/tabs/{tab}/commands", json={**cmd, "args": {"text": "go now"}})
        assert changed.status_code == 409
    finally:
        ctx.__exit__(None, None, None)


def test_a_completed_request_is_answered_from_the_record_after_the_bridge_restarts(settings: Settings) -> None:
    with running(settings) as c1:
        device_id, credential = pair(c1)
        (ctx, ws), welcome = connect_tab(c1, device_id, credential)
        rid = post(c1, welcome["tab_id"], "question", "key-done-1").json()["request"]["request_id"]
        msg = recv_until(ws, "prompt")
        ws.send_json({"type": "result", "request_id": msg["request_id"], "ok": True, "content": "the answer"})
        wait_for(lambda: request_status(c1, rid) == "completed")
        ctx.__exit__(None, None, None)
    with running(settings) as c2:  # a new process: nothing in memory
        assert hub_of(c2).requests == {}
        dup = post(c2, "tab-that-no-longer-exists", "question", "key-done-1")
        assert dup.status_code == 202
        body = dup.json()
        assert body["duplicate"] is True and body["request"]["request_id"] == rid
        assert body["response"]["status"] == "completed" and body["response"]["content"] == "the answer"
        assert post(c2, "x", "something else", "key-done-1").status_code == 409  # still bound to its payload


def test_a_request_the_page_had_received_becomes_uncertain_after_a_restart_and_is_never_resent(
    settings: Settings,
) -> None:
    with running(settings) as c1:
        device_id, credential = pair(c1)
        (ctx, ws), welcome = connect_tab(c1, device_id, credential)
        rid = post(c1, welcome["tab_id"], "post this once", "key-flight-1").json()["request"]["request_id"]
        recv_until(ws, "prompt")  # handed to the page; no answer yet
        crashed = crash_copy(settings, "crashed")  # the disk as a killed process leaves it
        ctx.__exit__(None, None, None)
    with running(crashed) as c2:
        rec = hub_of(c2).idem.get("key-flight-1")
        assert (
            rec is not None and rec.status == "uncertain" and rec.error and rec.error["code"] == "UNCERTAIN_SUBMISSION"
        )
        dup = post(c2, "gone", "post this once", "key-flight-1").json()
        assert dup["duplicate"] is True and dup["request"]["request_id"] == rid
        assert dup["response"]["status"] == "uncertain"
        device_id, credential = pair(c2)
        (ctx2, ws2), _ = connect_tab(c2, device_id, credential)
        try:
            ws2.send_json({"type": "heartbeat", "session_token": "x"})
            with pytest.raises(WebSocketDisconnect):
                while True:
                    assert ws2.receive_json()["type"] != "prompt", "an uncertain request must never be resent"
        finally:
            ctx2.__exit__(None, None, None)


def test_a_request_that_never_reached_the_page_is_cancelled_not_lost_after_a_restart(settings: Settings) -> None:
    with running(settings) as c1:
        device_id, credential = pair(c1)
        (ctx, ws), welcome = connect_tab(c1, device_id, credential)
        tab = welcome["tab_id"]
        ws.send_json({"type": "state", "condition": "waiting_for_user", "reason": "human check"})
        wait_for(lambda: c1.get(f"/v1/tabs/{tab}").json()["state"] == "WAITING_FOR_USER")
        post(c1, tab, "queued behind a check", "key-queued-1")  # blocked tab: never dispatched
        crashed = crash_copy(settings, "crashed")
        ctx.__exit__(None, None, None)
    with running(crashed) as c2:
        rec = hub_of(c2).idem.get("key-queued-1")
        assert rec is not None and rec.status == "cancelled" and rec.error and rec.error["code"] == "BRIDGE_RESTARTED"
        assert post(c2, "gone", "queued behind a check", "key-queued-1").json()["duplicate"] is True


def test_a_request_evicted_from_memory_is_still_recognised(client: TestClient) -> None:
    device_id, credential = pair(client)
    (ctx, ws), welcome = connect_tab(client, device_id, credential)
    try:
        rid = post(client, welcome["tab_id"], "once", "key-evict-1").json()["request"]["request_id"]
        msg = recv_until(ws, "prompt")
        ws.send_json({"type": "result", "request_id": msg["request_id"], "ok": True, "content": "done"})
        wait_for(lambda: request_status(client, rid) == "completed")
        hub_of(client).requests.clear()  # what the 500-request memory cap does to old requests
        again = post(client, welcome["tab_id"], "once", "key-evict-1").json()
        assert again["duplicate"] is True and again["response"]["content"] == "done"
        assert len(client.get(f"/v1/tabs/{welcome['tab_id']}").json()["queue"]) == 0
    finally:
        ctx.__exit__(None, None, None)


def test_retention_removes_only_old_finished_records(tmp_path: Any) -> None:
    store = IdempotencyStore(tmp_path / "s", retention_s=100)
    for key, status in (
        ("done", "completed"),
        ("fail", "failed"),
        ("stop", "cancelled"),
        ("unsure", "uncertain"),
        ("queued", "queued"),
        ("busy", "running"),
    ):
        assert store.create(key=key, request_id=f"r_{key}", kind="prompt", digest="d", tab_id="t", timeout_ms=1)
        if status not in ("queued",):
            store.update(f"r_{key}", status=status, dispatched=status in ("running", "uncertain"), finished=True)
    assert store.prune(now=time.time() + 50) == 0  # nothing is old enough yet
    removed = store.prune(now=time.time() + 1000)
    assert removed == 3
    assert {k for k in ("done", "fail", "stop", "unsure", "queued", "busy") if store.get(k)} == {
        "unsure",
        "queued",
        "busy",
    }
    # a late event never rewrites a final answer
    store.update("r_unsure", status="completed", content="late")
    rec = store.get("unsure")
    assert rec is not None and rec.status == "uncertain" and rec.content == ""


def test_concurrent_creation_of_one_key_has_one_winner(tmp_path: Any) -> None:
    store = IdempotencyStore(tmp_path / "s")
    kw: dict[str, Any] = {
        "key": "k",
        "kind": "prompt",
        "digest": payload_digest("prompt", text="x"),
        "tab_id": "t",
        "timeout_ms": 1,
    }
    assert store.create(request_id="r1", **kw) is not None
    assert store.create(request_id="r2", **kw) is None
    rec = store.get("k")
    assert rec is not None and rec.request_id == "r1"


def test_health_tells_the_backend_what_it_may_rely_on_and_the_epoch_changes_only_if_the_store_is_lost(
    settings: Settings,
) -> None:
    with running(settings) as c1:
        h1 = c1.get("/health").json()["idempotency"]
    with running(settings) as c2:
        h2 = c2.get("/health").json()["idempotency"]
    assert h1["persistent"] is True and h1["epoch"] == h2["epoch"]
    (settings.state_dir / "idempotency.sqlite3").unlink()
    for extra in ("-wal", "-shm"):
        (settings.state_dir / f"idempotency.sqlite3{extra}").unlink(missing_ok=True)
    with running(settings) as c3:
        assert c3.get("/health").json()["idempotency"]["epoch"] != h1["epoch"]  # earlier keys are gone, and it says so


def test_a_request_can_be_looked_up_by_its_key_without_sending_anything(settings: Settings) -> None:
    with running(settings) as c1:
        device_id, credential = pair(c1)
        (ctx, ws), welcome = connect_tab(c1, device_id, credential)
        assert c1.get("/v1/operations", params={"key": "key-never-used"}).json()["found"] is False
        rid = post(c1, welcome["tab_id"], "question", "mis_1:task_1:1").json()["request"]["request_id"]
        msg = recv_until(ws, "prompt")
        running_now = c1.get("/v1/operations", params={"key": "mis_1:task_1:1"}).json()
        assert running_now["status"] == "running" and running_now["dispatched"] is True and running_now["content"] == ""
        ws.send_json({"type": "result", "request_id": msg["request_id"], "ok": True, "content": "the answer"})
        wait_for(lambda: request_status(c1, rid) == "completed")
        ctx.__exit__(None, None, None)
    with running(settings) as c2:  # a new process: only the durable record is left
        seen = c2.get("/v1/operations", params={"key": "mis_1:task_1:1"}).json()
        assert seen["found"] and seen["status"] == "completed" and seen["content"] == "the answer"
        assert seen["epoch"] == hub_of(c2).idem.epoch
        assert hub_of(c2).requests == {}  # asking queued nothing
        assert c2.get("/v1/operations", params={"key": "x"}, headers={"Authorization": "Bearer no"}).status_code == 401
