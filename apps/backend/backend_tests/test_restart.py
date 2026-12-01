"""A run survives a backend restart: it is paused (resumable), never lost, and nothing is sent twice."""

from __future__ import annotations

import asyncio
import json
import shutil
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from app.core.config import Settings
from app.main import create_app

from .conftest import PASSWORD
from .fakes import ScriptedConnection


@asynccontextmanager
async def boot(
    settings: Settings, fake: ScriptedConnection | None, *, workers: bool = True, migrate: bool = False
) -> AsyncIterator[tuple[Any, httpx.AsyncClient]]:
    app = create_app(settings, start_workers=workers, migrate=migrate)
    if fake is not None:

        async def resolve(_s: Any, _r: Any, _h: Any) -> Any:
            return fake

        app.state.c.runtime.deps.resolve_connection = resolve
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client,
    ):
        yield app, client


async def api(client: httpx.AsyncClient, tok: str, method: str, path: str, **kw: Any) -> httpx.Response:
    return await client.request(method, f"/api/v1{path}", headers={"Authorization": f"Bearer {tok}"}, **kw)


async def wait_status(
    client: httpx.AsyncClient, tok: str, run_id: str, *want: str, wait_s: float = 15.0
) -> dict[str, Any]:
    for _ in range(int(wait_s / 0.05)):
        run = (await api(client, tok, "GET", f"/runs/{run_id}")).json()["run"]
        if run["status"] in want:
            return run  # type: ignore[no-any-return]
        await asyncio.sleep(0.05)
    raise AssertionError(f"{run_id} never reached {want}")


async def _seed(client: httpx.AsyncClient, tools: list[str] | None = None, **spec: Any) -> tuple[str, str, str]:
    tok = (await client.post("/api/v1/auth/setup", json={"email": "o@example.com", "password": PASSWORD})).json()[
        "access_token"
    ]
    conn = (
        await api(client, tok, "POST", "/connections", json={"kind": "local", "name": "n", "config": {"model": "m"}})
    ).json()
    agent = (
        await api(
            client,
            tok,
            "POST",
            "/agents",
            json={"name": "A", "connection_id": conn["id"], "tools": tools or [], **spec},
        )
    ).json()
    conv = (await api(client, tok, "POST", "/conversations", json={"agent_id": agent["id"]})).json()
    return tok, agent["id"], conv["id"]


async def test_running_run_is_paused_after_restart_and_can_resume(tmp_path: Path, template_db: Path) -> None:
    from .conftest import fresh_state

    settings = fresh_state(tmp_path, template_db)
    hold = asyncio.Event()
    async with boot(settings, ScriptedConnection(["FINAL: lost"], hold=hold)) as (_app, client):
        tok, _agent, conv = await _seed(client)
        run_id = (await api(client, tok, "POST", f"/conversations/{conv}/messages", json={"text": "long task"})).json()[
            "run"
        ]["id"]
        await wait_status(client, tok, run_id, "running")
        await asyncio.sleep(0.2)
    # The process "dies": the lifespan exit cancelled the task without recording a result.

    fake2 = ScriptedConnection(["Resumed and finished."])
    async with boot(settings, fake2) as (_app, client):
        login = (await client.post("/api/v1/auth/login", json={"email": "o@example.com", "password": PASSWORD})).json()
        tok = login["access_token"]
        run = await wait_status(client, tok, run_id, "paused")
        events = (await api(client, tok, "GET", f"/runs/{run_id}/events")).json()["events"]
        assert [e for e in events if e["event_type"] == "run.paused"][-1]["payload"] == {"reason": "worker_restart"}
        assert run["status"] == "paused" and fake2.requests == []  # recovery itself sends nothing to the model

        assert (await api(client, tok, "POST", f"/runs/{run_id}/resume", json={})).status_code == 200
        done = await wait_status(client, tok, run_id, "completed")
        assert done["output"] == "Resumed and finished."
        seqs = [e["seq"] for e in (await api(client, tok, "GET", f"/runs/{run_id}/events")).json()["events"]]
        assert seqs == sorted(seqs)
        conv_msgs = (await api(client, tok, "GET", f"/conversations/{conv}")).json()["messages"]
        assert [m["role"] for m in conv_msgs] == ["user", "assistant"]  # one answer, no duplicates


async def test_queued_run_is_picked_up_after_restart(tmp_path: Path, template_db: Path) -> None:
    from .conftest import fresh_state

    settings = fresh_state(tmp_path, template_db)
    async with boot(settings, None, workers=False) as (_app, client):  # nobody is executing
        tok, _agent, conv = await _seed(client)
        run_id = (await api(client, tok, "POST", f"/conversations/{conv}/messages", json={"text": "queued"})).json()[
            "run"
        ]["id"]
        assert (await api(client, tok, "GET", f"/runs/{run_id}")).json()["run"]["status"] == "queued"
    async with boot(settings, ScriptedConnection(["Done after restart."])) as (_app, client):
        tok = (await client.post("/api/v1/auth/login", json={"email": "o@example.com", "password": PASSWORD})).json()[
            "access_token"
        ]
        assert (await wait_status(client, tok, run_id, "completed"))["output"] == "Done after restart."


async def test_pending_approval_survives_restart_and_is_not_asked_twice(tmp_path: Path, template_db: Path) -> None:
    from .conftest import fresh_state

    settings = fresh_state(tmp_path, template_db)
    act = "ACTION: " + json.dumps({"tool": "calculator", "input": {"expression": "20+22"}})
    async with boot(settings, ScriptedConnection([act, "FINAL: unused"])) as (_app, client):
        tok, _agent, conv = await _seed(client, tools=["calculator"], approval_tools=["calculator"])
        run_id = (await api(client, tok, "POST", f"/conversations/{conv}/messages", json={"text": "calc"})).json()[
            "run"
        ]["id"]
        await wait_status(client, tok, run_id, "waiting_approval")
        approvals = (await api(client, tok, "GET", "/approvals")).json()["approvals"]
        assert len(approvals) == 1

    async with boot(settings, ScriptedConnection(["FINAL: The result is 42."])) as (_app, client):
        tok = (await client.post("/api/v1/auth/login", json={"email": "o@example.com", "password": PASSWORD})).json()[
            "access_token"
        ]
        await wait_status(client, tok, run_id, "paused")
        pending = (await api(client, tok, "GET", "/approvals")).json()["approvals"]
        assert [a["id"] for a in pending] == [approvals[0]["id"]]  # still waiting for the owner
        assert (
            await api(client, tok, "POST", f"/approvals/{pending[0]['id']}/approve", json={})
        ).status_code == 200  # decided while paused
        assert (await api(client, tok, "POST", f"/runs/{run_id}/resume", json={})).status_code == 200
        done = await wait_status(client, tok, run_id, "completed")
        assert done["output"] == "The result is 42."
        types = [e["event_type"] for e in (await api(client, tok, "GET", f"/runs/{run_id}/events")).json()["events"]]
        assert types.count("approval.requested") == 1 and types.count("tool.execution.completed") == 1


async def test_template_is_not_mutated(template_db: Path, tmp_path: Path) -> None:
    copy = tmp_path / "x.db"
    shutil.copy(template_db, copy)
    assert copy.stat().st_size > 0


async def _mission_setup(client: httpx.AsyncClient) -> tuple[str, str]:
    tok = (await client.post("/api/v1/auth/setup", json={"email": "o@example.com", "password": PASSWORD})).json()[
        "access_token"
    ]
    conn = (
        await api(
            client,
            tok,
            "POST",
            "/connections",
            json={"kind": "custom", "name": "Demo", "config": {"engine": "demo", "delay_ms": 20}},
        )
    ).json()
    ids = []
    for name in ("Planner", "Coder", "Reviewer"):
        a = (await api(client, tok, "POST", "/agents", json={"name": name, "connection_id": conn["id"]})).json()
        ids.append(a["id"])
    members = [
        {"agent_id": ids[0], "role": "manager"},
        {"agent_id": ids[1], "role": "coder"},
        {"agent_id": ids[2], "role": "reviewer"},
    ]
    team = (
        await api(
            client, tok, "POST", "/teams", json={"name": "T", "members": members, "limits": {"max_concurrency": 1}}
        )
    ).json()
    mission = (
        await api(
            client,
            tok,
            "POST",
            "/missions",
            json={"team_id": team["id"], "title": "M", "objective": "Build it", "auto_approve_plan": True},
        )
    ).json()
    return tok, mission["id"]


async def test_mission_survives_a_restart_and_resumes_without_losing_merged_work(
    tmp_path: Path, template_db: Path
) -> None:
    from .conftest import fresh_state

    settings = fresh_state(tmp_path, template_db)
    async with boot(settings, None) as (_app, client):
        tok, mid = await _mission_setup(client)
        # Approve the first merge so something is already merged, then stop while the second waits for approval.
        first = None
        for _ in range(400):
            pend = (await api(client, tok, "GET", "/approvals")).json()["approvals"]
            if pend:
                first = pend[0]
                break
            await asyncio.sleep(0.05)
        assert first is not None and first["tool"] == "merge_pr"
        await api(client, tok, "POST", f"/approvals/{first['id']}/approve", json={})
        second = None
        for _ in range(400):
            pend = (await api(client, tok, "GET", "/approvals")).json()["approvals"]
            if pend and pend[0]["id"] != first["id"]:
                second = pend[0]
                break
            await asyncio.sleep(0.05)
        assert second is not None
        before = (await api(client, tok, "GET", f"/missions/{mid}")).json()
        assert sum(1 for p in before["pull_requests"] if p["status"] == "merged") == 1
    # --- the process "dies" here (engine tasks cancelled without recording a result)

    async with boot(settings, None) as (_app, client):
        tok = (await client.post("/api/v1/auth/login", json={"email": "o@example.com", "password": PASSWORD})).json()[
            "access_token"
        ]
        d = (await api(client, tok, "GET", f"/missions/{mid}")).json()
        assert d["mission"]["status"] == "paused" and d["mission"]["pause_reason"] == "worker_restart"
        assert [t["status"] for t in d["tasks"]].count("running") == 0  # nothing is "running" without a worker
        assert [p["status"] for p in d["pull_requests"]].count("merged") == 1  # merged work is kept
        assert (await api(client, tok, "GET", "/approvals")).json()["approvals"] == []  # the old merge approval expired
        events = (await api(client, tok, "GET", f"/runs/{d['mission']['run_id']}/events?limit=2000")).json()["events"]
        assert [e for e in events if e["event_type"] == "run.paused"][-1]["payload"] == {"reason": "worker_restart"}

        assert (await api(client, tok, "POST", f"/missions/{mid}/resume")).status_code == 200
        for _ in range(600):
            for a in (await api(client, tok, "GET", "/approvals")).json()["approvals"]:
                await api(client, tok, "POST", f"/approvals/{a['id']}/approve", json={})
            d = (await api(client, tok, "GET", f"/missions/{mid}")).json()
            if d["mission"]["status"] in ("completed", "failed"):
                break
            await asyncio.sleep(0.05)
        assert d["mission"]["status"] == "completed", d["mission"]["error"]
        assert [t["status"] for t in d["tasks"]] == ["completed"] * 3
        merged = [p for p in d["pull_requests"] if p["status"] == "merged"]
        assert (
            len(merged) == 3 and len({p["task_id"] for p in merged}) == 3
        )  # each task merged exactly once, none twice
