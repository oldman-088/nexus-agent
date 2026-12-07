"""Provider independence inside missions (MOCK: scripted connections stand in for Ollama, an API and a browser tab).

What is proven: every agent's calls go to *that agent's own* connection, kinds may be mixed in one mission, and the
owner's fallback list is honoured for mission calls with the same strict rules as in chats (never silent, never after an
uncertain delivery, never without a configured list). What is NOT proven: any real provider.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from app.connections.base import ConnectionFailure
from app.connections.demo import DemoConnection

from .conftest import Env
from .team_helpers import detail, drive, events, new_mission


class Kind(DemoConnection):
    """A demo model that records which agent talked to it and can be made to fail."""

    def __init__(self, cid: str, kind: str, fail: ConnectionFailure | None = None) -> None:
        super().__init__(cid, 5)
        self.kind = kind  # type: ignore[assignment]
        self.fail = fail
        self.callers: list[str] = []

    def _reply(self, user: str, system: str) -> str:
        who = system.splitlines()[0] if system else ""
        if self.fail is not None and "Coder A" in who:
            raise self.fail
        self.callers.append(who)
        return super()._reply(user, system)


async def conn_row(env: Env, name: str) -> str:
    r = await env.api("POST", "/connections", json={"kind": "custom", "name": name, "config": {"engine": "demo"}})
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]  # type: ignore[no-any-return]


async def mixed_team(env: Env, *, fallback_for_a: list[str] | None = None, a_fail: ConnectionFailure | None = None):
    """Manager on 'local', Coder A on 'bridge', Coder B and the reviewer on 'api'."""
    ids = {k: await conn_row(env, k) for k in ("local", "bridge", "api", "spare")}
    conns = {
        ids["local"]: Kind(ids["local"], "local"),
        ids["bridge"]: Kind(ids["bridge"], "browser_session", a_fail),
        ids["api"]: Kind(ids["api"], "api"),
        ids["spare"]: Kind(ids["spare"], "api"),
    }

    async def build(_s: Any, row: Any) -> Kind:
        return conns[row.id]

    env.c.workforce.d.build_connection = build

    async def agent(name: str, conn: str, **extra: Any) -> dict[str, Any]:
        return await env.make_agent(name=name, connection_id=ids[conn], role=name, **extra)

    manager = await agent("Planner", "local")
    a = await agent("Coder A", "bridge", fallback_connection_ids=[ids[x] for x in (fallback_for_a or [])])
    b = await agent("Coder B", "api")
    rev = await agent("Reviewer", "api")
    members = [
        {"agent_id": manager["id"], "role": "manager", "capabilities": []},
        {"agent_id": a["id"], "role": "coder", "capabilities": ["python"]},
        {"agent_id": b["id"], "role": "coder", "capabilities": ["python"]},
        {"agent_id": rev["id"], "role": "reviewer", "capabilities": []},
    ]
    r = await env.api(
        "POST", "/teams", json={"name": "Mixed", "pattern": "hierarchical", "limits": {}, "members": members}
    )
    assert r.status_code == 201, r.text
    return r.json(), ids, conns


async def test_every_agent_talks_only_to_its_own_connection_kind(env: Env) -> None:
    team, ids, conns = await mixed_team(env)
    m = await new_mission(env, team["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    seen = {k: {c.split(" ")[-1] if "Coder" in c else c for c in conns[ids[k]].callers} for k in ids}
    assert all("Planner" in c for c in conns[ids["local"]].callers) and conns[ids["local"]].callers
    assert all("Coder A" in c for c in conns[ids["bridge"]].callers)
    assert all(("Coder B" in c) or ("Reviewer" in c) for c in conns[ids["api"]].callers)
    assert not conns[ids["spare"]].callers  # an unused connection is never touched
    assert seen["local"] and seen["bridge"] and seen["api"]


async def test_a_configured_fallback_takes_over_visibly_when_the_main_connection_is_down(env: Env) -> None:
    down = ConnectionFailure("bridge_unavailable", "The bridge is not running.")
    team, ids, conns = await mixed_team(env, fallback_for_a=["spare"], a_fail=down)
    m = await new_mission(env, team["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert any("Coder A" in c for c in conns[ids["spare"]].callers)  # the owner's fallback answered for Coder A
    assert not conns[ids["bridge"]].callers  # the primary never answered
    used = [e for e in await events(env, d["mission"]["run_id"]) if e["event_type"] == "connection.fallback_used"]
    assert used and used[0]["payload"]["from_connection_id"] == ids["bridge"]
    assert used[0]["payload"]["to_connection_id"] == ids["spare"]  # recorded, never silent


async def test_without_a_fallback_list_nothing_is_switched(env: Env) -> None:
    down = ConnectionFailure("bridge_unavailable", "The bridge is not running.")
    team, ids, conns = await mixed_team(env, a_fail=down)  # Coder A has no fallback
    m = await new_mission(env, team["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert not any("Coder A" in c for k in ("local", "api", "spare") for c in conns[ids[k]].callers)
    assert not [e for e in await events(env, d["mission"]["run_id"]) if e["event_type"] == "connection.fallback_used"]
    assert d["mission"]["status"] in ("completed", "failed")  # Coder B may finish the work; Coder A never leaked


async def test_an_uncertain_delivery_is_never_sent_to_another_provider(env: Env) -> None:
    maybe_sent = ConnectionFailure("bridge_timeout", "No answer; the prompt may have arrived.", uncertain=True)
    team, ids, conns = await mixed_team(env, fallback_for_a=["spare"], a_fail=maybe_sent)
    m = await new_mission(env, team["id"], auto_approve_plan=True)
    # The worker keeps waiting for its own link (that is the designed behaviour for an uncertain delivery); give it
    # time to try, then stop the mission. The prompt must never have reached the spare provider.
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        d = await detail(env, m["id"])
        if any(t["status"] == "running" for t in d["tasks"]):
            break
        await asyncio.sleep(0.1)
    await asyncio.sleep(3)
    assert not any("Coder A" in c for c in conns[ids["spare"]].callers)  # no duplicate external submission
    await env.api("POST", f"/missions/{m['id']}/cancel")
