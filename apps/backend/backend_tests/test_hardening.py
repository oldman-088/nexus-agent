"""AutoGen adapter, rate limit, backup and restore, indexes, telemetry and the cancel fix."""

from __future__ import annotations

import asyncio
import sqlite3
import tarfile
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from app import backup
from app.core.config import Settings
from app.core.ratelimit import RateLimiter
from app.main import create_app
from app.runtimes.adapters import autogen
from app.telemetry import listener
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from .conftest import Env, fresh_state
from .fakes import ScriptedConnection
from .team_helpers import make_team

needs_autogen = pytest.mark.skipif(
    not autogen.installed(), reason="optional AutoGen adapter not installed (scripts/install-adapter.sh autogen)"
)


async def demo_connection(env: Env) -> str:
    r = await env.api("POST", "/connections", json={"kind": "custom", "name": "Demo", "config": {"engine": "demo"}})
    return r.json()["id"]  # type: ignore[no-any-return]


# ---------------------------------------------------------------- optional runtime
async def test_the_platform_works_without_any_adapter(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(autogen, "installed", lambda: False)
    runtimes = (await env.api("GET", "/system/runtimes")).json()["runtimes"]
    assert {r["name"]: r["installed"] for r in runtimes} == {"native": True, "autogen": False}
    r = await env.api("POST", "/agents", json={"name": "x", "runtime": "autogen"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "runtime_not_installed"


@needs_autogen
async def test_autogen_runs_a_writer_and_a_critic_through_the_nexus_connection(env: Env) -> None:
    model = ScriptedConnection(["a first draft", "please add a title", "TITLE: a better draft", "APPROVE"])
    env.use(model)
    agent = await env.make_agent(runtime="autogen", connection_id=await demo_connection(env))
    conv, run_id = await env.chat(agent["id"], "write something")
    done = await env.wait_run(run_id, wait_s=60)
    assert done["status"] == "completed" and done["output"] == "TITLE: a better draft", done
    events = await env.events(run_id)
    said = [e["payload"]["content"] for e in events if e["event_type"] == "agent.message" and not e["payload"]["final"]]
    assert said == [
        "[writer] a first draft",
        "[critic] please add a title",
        "[writer] TITLE: a better draft",
        "[critic] APPROVE",
    ]
    assert len([e for e in events if e["event_type"] == "provider.response.received"]) == 4
    started = next(e for e in events if e["event_type"] == "agent.started")
    assert started["payload"]["runtime"] == "autogen"
    assert "Be brief." in model.requests[0].messages[0].content
    stored = (await env.api("GET", f"/conversations/{conv}")).json()["messages"]
    assert stored[-1]["content"] == "TITLE: a better draft"


@needs_autogen
async def test_autogen_respects_the_step_limit_and_declares_what_it_cannot_do(env: Env) -> None:
    env.use(ScriptedConnection(["draft", "again"] * 5))
    cid = await demo_connection(env)
    agent = await env.make_agent(runtime="autogen", connection_id=cid, limits={"max_steps": 2})
    _c, run_id = await env.chat(agent["id"], "loop")
    assert (await env.wait_run(run_id, wait_s=60))["error"]["code"] == "STEP_LIMIT"
    r = await env.api("POST", "/agents", json={"name": "y", "runtime": "autogen", "tools": ["calculator"]})
    assert r.json()["detail"]["code"] == "runtime_no_tools"
    caps = (await env.api("GET", "/system/runtimes")).json()["runtimes"][1]["capabilities"]
    assert caps["resume"] is False and caps["pause"] is False


# ---------------------------------------------------------------- rate limit
def test_the_sliding_window_limits_each_caller() -> None:
    limit = RateLimiter(2)
    assert [limit.allow("a", t) == 0 for t in (0.0, 1.0, 2.0)] == [True, True, False]
    assert limit.allow("b", 2.0) == 0 and limit.allow("a", 61.5) == 0
    assert RateLimiter(0).allow("a") == 0
    assert "secret-token" not in RateLimiter.key("1.2.3.4", "Bearer secret-token")


async def test_too_many_requests_get_429_but_health_stays_open(tmp_path: Path, template_db: Path) -> None:
    base = fresh_state(tmp_path, template_db)
    settings = Settings(state_dir=base.state_dir, bridge_state_dir=base.bridge_state_dir, rate_limit_per_minute=3)
    app = create_app(settings, migrate=False)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client,
    ):
        codes = [(await client.get("/api/v1/agents")).status_code for _ in range(5)]
        assert codes == [401, 401, 401, 429, 429]
        limited = await client.get("/api/v1/agents")
        assert int(limited.headers["retry-after"]) >= 1
        assert (await client.get("/api/v1/health")).status_code == 200


# ---------------------------------------------------------------- backup
async def test_backup_and_restore_round_trip(env: Env, tmp_path: Path) -> None:
    await env.make_agent(name="Kept")
    source = env.c.settings
    archive = tmp_path / "b.tar.gz"
    await asyncio.to_thread(backup.create, source, archive)
    assert archive.stat().st_mode & 0o077 == 0
    with pytest.raises(backup.BackupError, match="already exists"):
        backup.create(source, archive)
    with pytest.raises(backup.BackupError, match="not empty"):
        backup.restore(source, archive)
    target = Settings(state_dir=tmp_path / "restored")
    await asyncio.to_thread(backup.restore, target, archive)
    db = sqlite3.connect(target.state_dir / "nexus.db")
    assert db.execute("SELECT name FROM agents").fetchall() == [("Kept",)]
    db.close()


def test_a_foreign_archive_is_refused(tmp_path: Path) -> None:
    (tmp_path / "evil").write_text("x")
    archive = tmp_path / "e.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(tmp_path / "evil", arcname="nexus.db")
        tar.add(tmp_path / "evil", arcname="../escape")
    with pytest.raises(backup.BackupError, match="not a NEXUS backup"):
        backup.restore(Settings(state_dir=tmp_path / "s"), archive)
    assert not (tmp_path / "escape").exists()


# ---------------------------------------------------------------- performance
@pytest.mark.parametrize(
    ("query", "index"),
    [
        ("SELECT * FROM runs WHERE organization_id='o' ORDER BY created_at DESC LIMIT 50", "ix_runs_org_created"),
        (
            "SELECT * FROM events WHERE organization_id='o' AND event_type='run.failed' AND created_at>0",
            "ix_events_org_type_created",
        ),
        (
            "SELECT * FROM events WHERE organization_id='o' AND id>5 ORDER BY id LIMIT 500",
            "ix_events_org",
        ),  # either organization index serves it
        ("SELECT * FROM events WHERE run_id='r' ORDER BY sequence", "ix_events_run_sequence"),
        ("SELECT * FROM approvals WHERE organization_id='o' AND status='pending'", "ix_approvals_org_status"),
    ],
)
def test_hot_queries_use_an_index(template_db: Path, query: str, index: str) -> None:
    db = sqlite3.connect(template_db)
    plan = " ".join(str(r) for r in db.execute("EXPLAIN QUERY PLAN " + query))
    db.close()
    assert index in plan, plan


# ---------------------------------------------------------------- telemetry
async def test_spans_carry_ids_and_durations_never_content(env: Env) -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    env.c.bus.listeners.append(listener(provider.get_tracer("test")))
    env.use(
        ScriptedConnection(['ACTION: {"tool": "calculator", "input": {"expression": "40+2"}}', "FINAL: SECRET-ANSWER"])
    )
    agent = await env.make_agent(tools=["calculator"], connection_id=await demo_connection(env))
    _c, run_id = await env.chat(agent["id"], "SECRET-PROMPT")
    await env.wait_run(run_id)
    spans = exporter.get_finished_spans()
    assert {"tool.execution.completed", "provider.response.received", "run.completed"} <= {s.name for s in spans}
    text = " ".join(str(dict(s.attributes or {})) for s in spans)
    assert run_id in text and "SECRET" not in text and "40+2" not in text


# ---------------------------------------------------------------- fix found earlier
async def test_cancelling_a_workflow_cancels_the_mission_its_team_node_started(env: Env) -> None:
    team = await make_team(env, delay=0)
    d = {
        "schema_version": 1,
        "nodes": [
            {"id": "start", "type": "start", "config": {}},
            {
                "id": "t",
                "type": "team",
                "config": {"team_id": team["team"]["id"], "title": "M", "objective": "Build it"},
            },
            {"id": "e", "type": "end", "config": {}},
        ],
        "edges": [{"id": "a", "source": "start", "target": "t"}, {"id": "b", "source": "t", "target": "e"}],
    }
    wf = (await env.api("POST", "/workflows", json={"name": "T", "definition": d})).json()["id"]
    run_id = (await env.api("POST", f"/workflows/{wf}/runs", json={})).json()["run_id"]
    deadline = time.monotonic() + 15
    missions: list[dict[str, Any]] = []
    while not (missions and missions[0]["status"] == "awaiting_plan_approval"):
        assert time.monotonic() < deadline, missions
        await asyncio.sleep(0.1)
        missions = (await env.api("GET", "/missions")).json()["missions"]
    await env.api("POST", f"/runs/{run_id}/cancel")
    assert (await env.wait_run(run_id))["status"] == "cancelled"
    assert (await env.api("GET", "/missions")).json()["missions"][0]["status"] == "cancelled"
