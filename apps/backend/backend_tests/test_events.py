from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pytest
from app.core.config import Settings
from app.core.redact import redact
from app.db.models import Event, Run
from app.events.generated import EVENT_TYPES, PAYLOAD_MODELS
from app.events.store import EventBus, UnknownEventType, append_event, validate_payload
from app.main import create_app
from pydantic import ValidationError
from sqlalchemy import func, select
from starlette.testclient import TestClient

from .conftest import PASSWORD, Env
from .fakes import ScriptedConnection
from .test_runtime import setup_agent


async def _a_run(env: Env) -> str:
    agent = await setup_agent(env, ScriptedConnection(["hi"]))
    _, run_id = await env.chat(agent["id"], "x")
    await env.wait_run(run_id)
    return run_id


async def test_event_is_part_of_the_transaction(env: Env) -> None:
    run_id = await _a_run(env)
    org = next(iter({e["organization_id"] for e in await env.events(run_id)}))
    async with env.c.db.session() as s:
        before_seq = (await s.get(Run, run_id)).last_sequence  # type: ignore[union-attr]
        before_count = (await s.execute(select(func.count()).select_from(Event))).scalar_one()

    async with env.c.bus.subscribe(org) as queue:
        # Rolled back: nothing stored, nothing published, the sequence counter did not move.
        async with env.c.db.session() as s:
            await append_event(
                s,
                organization_id=org,
                event_type="system.health",
                payload={"component": "x", "status": "ok"},
                run_id=run_id,
            )
            await s.rollback()
        assert queue.empty()
        async with env.c.db.session() as s:
            assert (await s.get(Run, run_id)).last_sequence == before_seq  # type: ignore[union-attr]
            assert (await s.execute(select(func.count()).select_from(Event))).scalar_one() == before_count
        # Committed: stored once and published after the commit.
        async with env.c.db.session() as s:
            ev = await append_event(
                s,
                organization_id=org,
                event_type="system.health",
                payload={"component": "x", "status": "ok"},
                run_id=run_id,
            )
            assert queue.empty()  # not visible to clients before the commit
            await s.commit()
        wire = queue.get_nowait()
        assert wire is not None and wire["event_id"] == ev.event_id and wire["sequence"] == before_seq + 1


async def test_payloads_are_validated_and_redacted() -> None:
    with pytest.raises(UnknownEventType):
        validate_payload("made.up", {})
    with pytest.raises(ValidationError):
        validate_payload("run.failed", {"code": "x"})  # message is required
    with pytest.raises(ValidationError):
        validate_payload("run.paused", {"reason": "x", "surprise": 1})  # extra fields are refused
    out = validate_payload(
        "tool.execution.started",
        {
            "call_id": "c",
            "tool": "http_get",
            "input": {
                "url": "http://x",
                "api_key": "sk-abcdefghijklmnop",
                "headers": {"Authorization": "Bearer abcdefghijkl"},
            },
        },
    )
    assert (
        out["input"]["api_key"] == "[redacted]"
        and out["input"]["headers"]["Authorization"] == "[redacted]"
        and out["input"]["url"] == "http://x"
    )
    assert redact({"note": "token is Bearer abcdefghijklmnop ok"})["note"] == "token is [redacted] ok"


def test_every_generated_event_type_has_a_model() -> None:
    assert len(EVENT_TYPES) == len(PAYLOAD_MODELS) >= 25
    assert {
        "run.created",
        "tool.execution.completed",
        "approval.requested",
        "browser.waiting_for_user",
        "provider.response.received",
    } <= set(EVENT_TYPES)


async def test_bus_is_per_organization() -> None:
    bus = EventBus()
    async with bus.subscribe("org_a") as qa, bus.subscribe("org_b") as qb:
        bus.publish("org_a", {"seq": 1, "event_type": "x"})
        assert qa.get_nowait()["seq"] == 1 and qb.empty()


def _client_with_run(tmp: Path) -> tuple[TestClient, dict[str, str], Any]:
    app = create_app(Settings(state_dir=tmp, bridge_state_dir=tmp, worker_heartbeat_s=0.2))
    fake = ScriptedConnection(["first answer", "second answer"])

    async def resolve(_s: Any, _r: Any, _h: Any) -> Any:
        return fake

    app.state.c.runtime.deps.resolve_connection = resolve
    return TestClient(app, base_url="http://127.0.0.1"), {}, app


def test_websocket_replays_from_the_last_event_id() -> None:
    tmp = Path(tempfile.mkdtemp())
    client, _, _ = _client_with_run(tmp)
    with client:
        tok = client.post("/api/v1/auth/setup", json={"email": "o@example.com", "password": PASSWORD}).json()[
            "access_token"
        ]
        h = {"Authorization": f"Bearer {tok}"}
        conn = client.post(
            "/api/v1/connections", headers=h, json={"kind": "local", "name": "n", "config": {"model": "m"}}
        ).json()
        agent = client.post("/api/v1/agents", headers=h, json={"name": "A", "connection_id": conn["id"]}).json()
        conv = client.post("/api/v1/conversations", headers=h, json={"agent_id": agent["id"]}).json()

        def collect(after: int, until: str | None, **headers: str) -> list[dict[str, Any]]:
            got: list[dict[str, Any]] = []
            with client.websocket_connect(
                "ws://127.0.0.1/api/v1/events/ws", headers={"origin": "http://127.0.0.1:5173", **headers}
            ) as ws:
                ws.send_json({"type": "auth", "token": tok})
                ws.send_json({"type": "subscribe", "after": after})
                while True:
                    msg = ws.receive_json()
                    if msg["type"] == "event":
                        got.append(msg["event"])
                        if until and msg["event"]["event_type"] == until:
                            return got
                    elif msg["type"] == "ready" and until is None:
                        return got
            return got

        # Live: subscribe first, then run a chat turn.
        live: list[dict[str, Any]] = []
        with client.websocket_connect(
            "ws://127.0.0.1/api/v1/events/ws", headers={"origin": "http://127.0.0.1:5173"}
        ) as ws:
            ws.send_json({"type": "auth", "token": tok})
            ws.send_json({"type": "subscribe", "after": 0})
            assert ws.receive_json()["type"] == "ready"
            client.post(f"/api/v1/conversations/{conv['id']}/messages", headers=h, json={"text": "one"})
            while True:
                msg = ws.receive_json()
                if msg["type"] == "event":
                    live.append(msg["event"])
                    if msg["event"]["event_type"] == "run.completed":
                        break
        persisted_live = [e for e in live if e["seq"] is not None]
        assert any(e["event_type"] == "agent.stream" and e["seq"] is None for e in live)  # streamed, not stored
        seqs = [e["seq"] for e in persisted_live]
        assert seqs == sorted(seqs) and len(seqs) == len(set(seqs))

        # Reconnect with the last id: nothing is replayed twice.
        last = seqs[-1]
        assert collect(last, None) == []
        # Start another turn, reconnect from `last`: only the new events arrive, in order.
        client.post(f"/api/v1/conversations/{conv['id']}/messages", headers=h, json={"text": "two"})
        new = collect(last, "run.completed")
        assert new and all(e["seq"] > last for e in new if e["seq"] is not None)
        assert new[0]["event_type"] == "run.created"
        # From zero we get the whole persisted history and no stream chunks.
        everything = collect(0, None)
        assert [e["seq"] for e in everything] == sorted(e["seq"] for e in everything)
        assert "agent.stream" not in {e["event_type"] for e in everything}
        assert {"run.created", "run.completed"} <= {e["event_type"] for e in everything}

        # Access control on the socket.
        with (
            pytest.raises(Exception),  # noqa: B017
            client.websocket_connect("ws://127.0.0.1/api/v1/events/ws", headers={"origin": "http://evil.example"}),
        ):
            pass
        with client.websocket_connect(
            "ws://127.0.0.1/api/v1/events/ws", headers={"origin": "http://127.0.0.1:5173"}
        ) as ws:
            ws.send_json({"type": "auth", "token": "wrong"})
            with pytest.raises(Exception):  # noqa: B017
                ws.receive_json()


def test_run_timeline_endpoint_paginates() -> None:
    tmp = Path(tempfile.mkdtemp())
    client, _, _ = _client_with_run(tmp)
    with client:
        tok = client.post("/api/v1/auth/setup", json={"email": "o@example.com", "password": PASSWORD}).json()[
            "access_token"
        ]
        h = {"Authorization": f"Bearer {tok}"}
        conn = client.post(
            "/api/v1/connections", headers=h, json={"kind": "local", "name": "n", "config": {"model": "m"}}
        ).json()
        agent = client.post("/api/v1/agents", headers=h, json={"name": "A", "connection_id": conn["id"]}).json()
        conv = client.post("/api/v1/conversations", headers=h, json={"agent_id": agent["id"]}).json()
        run_id = client.post(f"/api/v1/conversations/{conv['id']}/messages", headers=h, json={"text": "one"}).json()[
            "run"
        ]["id"]
        import time

        for _ in range(100):
            if client.get(f"/api/v1/runs/{run_id}", headers=h).json()["run"]["status"] == "completed":
                break
            time.sleep(0.05)
        allv = client.get(f"/api/v1/runs/{run_id}/events", headers=h).json()["events"]
        first_two = client.get(f"/api/v1/runs/{run_id}/events", headers=h, params={"limit": 2}).json()["events"]
        rest = client.get(f"/api/v1/runs/{run_id}/events", headers=h, params={"after": first_two[-1]["seq"]}).json()[
            "events"
        ]
        assert [e["seq"] for e in first_two + rest] == [e["seq"] for e in allv]
        assert json.dumps(allv).count("first answer") >= 1
