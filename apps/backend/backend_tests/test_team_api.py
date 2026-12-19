from __future__ import annotations

import time
from typing import Any

from .conftest import Env, add_user, owner_org_id
from .team_helpers import detail, drive, make_team, new_mission


async def conn_and_agents(env: Env, n: int = 3) -> tuple[str, list[dict[str, Any]]]:
    conn = (
        await env.api(
            "POST", "/connections", json={"kind": "custom", "name": "Demo", "config": {"engine": "demo", "delay_ms": 0}}
        )
    ).json()
    return conn["id"], [await env.make_agent(name=f"A{i}", connection_id=conn["id"]) for i in range(n)]


# ----------------------------------------------------------------------------- teams
async def test_team_crud_and_validation(env: Env) -> None:
    _, agents = await conn_and_agents(env)
    body = {
        "name": "T",
        "pattern": "parallel",
        "limits": {"max_workers": 4},
        "members": [
            {"agent_id": agents[0]["id"], "role": "Manager", "capabilities": ["Planning", "planning"]},
            {"agent_id": agents[1]["id"], "role": "coder"},
        ],
    }
    r = await env.api("POST", "/teams", json=body)
    assert r.status_code == 201
    team = r.json()
    assert (
        team["pattern"] == "parallel" and team["limits"]["max_workers"] == 4 and team["limits"]["max_concurrency"] == 64
    )  # defaults fill the rest
    assert [m["role"] for m in team["members"]] == ["manager", "coder"] and team["members"][0]["capabilities"] == [
        "planning"
    ]
    assert team["members"][0]["agent_name"] == "A0" and team["members"][0]["avatar_color"]

    upd = await env.api("PUT", f"/teams/{team['id']}", json={**body, "name": "T2", "members": body["members"][:1]})
    assert upd.json()["name"] == "T2" and len(upd.json()["members"]) == 1
    assert len((await env.api("GET", "/teams")).json()["teams"]) == 1
    for bad in (
        {**body, "pattern": "chaos"},
        {**body, "limits": {"max_workers": 99}},
        {**body, "limits": {"nonsense": 1}},
        {**body, "limits": {"max_workers": 0}},
        {**body, "members": [{"agent_id": "agent_missing", "role": "coder"}]},
        {**body, "members": [body["members"][0], body["members"][0]]},
        {**body, "members": [{"agent_id": agents[0]["id"], "role": "Bad Role!"}]},
        {**body, "name": ""},
    ):
        assert (await env.api("POST", "/teams", json=bad)).status_code in (422, 400), bad
    assert (await env.api("DELETE", f"/teams/{team['id']}")).status_code == 204
    assert (await env.api("GET", f"/teams/{team['id']}")).status_code == 404


async def test_mission_needs_a_complete_team(env: Env) -> None:
    cid, agents = await conn_and_agents(env, 3)

    async def team(members: list[dict[str, Any]]) -> str:
        return (await env.api("POST", "/teams", json={"name": "x", "members": members})).json()["id"]

    async def attempt(tid: str) -> Any:
        return await env.api("POST", "/missions", json={"team_id": tid, "title": "t", "objective": "o"})

    m, c, r = (
        {"agent_id": agents[0]["id"], "role": "manager"},
        {"agent_id": agents[1]["id"], "role": "coder"},
        {"agent_id": agents[2]["id"], "role": "reviewer"},
    )
    assert (await attempt(await team([c, r]))).json()["detail"]["code"] == "team_no_manager"
    assert (await attempt(await team([m, c]))).json()["detail"]["code"] == "team_no_reviewer"
    assert (await attempt(await team([m, r]))).json()["detail"]["code"] == "team_no_worker"
    await env.api("POST", f"/agents/{agents[1]['id']}/enabled", json={"enabled": False})
    assert (await attempt(await team([m, c, r]))).json()["detail"]["code"] == "agent_disabled"
    lonely = await env.make_agent(name="No connection")
    t2 = await team([m, {"agent_id": lonely["id"], "role": "coder"}, r])
    assert (await attempt(t2)).json()["detail"]["code"] == "member_no_connection"
    assert cid


async def test_team_with_missions_cannot_be_deleted_and_limits_are_capped(env: Env) -> None:
    t = await make_team(env)
    m = await new_mission(env, t["team"]["id"])
    assert (await env.api("DELETE", f"/teams/{t['team']['id']}")).json()["detail"]["code"] == "in_use"
    r = await env.api(
        "POST",
        "/missions",
        json={"team_id": t["team"]["id"], "title": "x", "objective": "y", "limits": {"max_workers": 100}},
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "invalid_limit"
    assert (
        m["limits"]["max_retries"] == 2 and m["limits"]["max_replans"] == 1
    )  # hard caps exist and defaults are visible
    await env.api("POST", f"/missions/{m['id']}/cancel")


# ----------------------------------------------------------------------------- isolation and RBAC
async def test_organizations_cannot_see_each_others_teams_missions_prs_or_messages(env: Env) -> None:
    t = await make_team(env)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    pr_id = d["pull_requests"][0]["id"]
    hb = await add_user(env, email="b@example.com", role="owner", org_name="Org B")
    for path in (
        f"/teams/{t['team']['id']}",
        f"/missions/{m['id']}",
        f"/pull-requests/{pr_id}",
        f"/messages?mission_id={m['id']}",
        f"/messages?agent_id={t['manager']['id']}",
    ):
        assert (await env.api("GET", path, headers=hb)).status_code == 404, path
    for path in ("/teams", "/missions", "/pull-requests", "/messages"):
        data = (await env.api("GET", path, headers=hb)).json()
        assert not any(data.values()), path
    posts = (
        (f"/missions/{m['id']}/pause", None),
        (f"/missions/{m['id']}/cancel", None),
        (f"/missions/{m['id']}/approve-plan", None),
        (f"/missions/{m['id']}/tasks/{d['tasks'][0]['id']}/retry", None),
        (f"/agents/{t['manager']['id']}/stop", None),
    )
    for path, body in posts:
        assert (await env.api("POST", path, headers=hb, json=body)).status_code == 404, path
    assert (await env.api("PUT", f"/teams/{t['team']['id']}", headers=hb, json={"name": "x"})).status_code in (404, 422)
    assert (await env.api("DELETE", f"/teams/{t['team']['id']}", headers=hb)).status_code == 404
    r = await env.api(
        "POST", "/missions", headers=hb, json={"team_id": t["team"]["id"], "title": "x", "objective": "y"}
    )
    assert r.status_code == 404
    om = (await env.api("GET", "/org-map", headers=hb)).json()
    assert om["teams"] == [] and om["agents"] == [] and om["connections"] == []
    assert (await env.api("GET", "/dashboard", headers=hb)).json()["agents"] == 0


async def test_roles_for_teams_missions_and_the_emergency_stop(env: Env) -> None:
    t = await make_team(env)
    org = await owner_org_id(env)
    viewer = await add_user(env, email="v@example.com", role="viewer", org_id=org)
    member = await add_user(env, email="m@example.com", role="member", org_id=org)
    admin = await add_user(env, email="ad@example.com", role="admin", org_id=org)
    mission = {"team_id": t["team"]["id"], "title": "x", "objective": "y"}
    assert (await env.api("GET", "/missions", headers=viewer)).status_code == 200 and (
        await env.api("GET", "/teams", headers=viewer)
    ).status_code == 200
    assert (await env.api("POST", "/missions", headers=viewer, json=mission)).status_code == 403
    assert (await env.api("POST", "/teams", headers=viewer, json={"name": "x"})).status_code == 403
    assert (
        await env.api(
            "POST", "/messages", headers=viewer, json={"kind": "broadcast", "content": "hi", "mission_id": "x"}
        )
    ).status_code == 403
    created = await env.api("POST", "/missions", headers=member, json=mission)
    assert created.status_code == 201
    mid = created.json()["id"]
    assert (await env.api("POST", f"/missions/{mid}/cancel", headers=viewer)).status_code == 403
    assert (await env.api("POST", "/system/emergency-stop", headers=member, json={"engaged": True})).status_code == 403
    assert (await env.api("POST", "/system/emergency-stop", headers=viewer, json={"engaged": True})).status_code == 403
    assert (await env.api("POST", "/system/emergency-stop", headers=admin, json={"engaged": True})).status_code == 200
    assert (await env.api("GET", "/system/emergency-stop", headers=viewer)).json() == {"engaged": True}
    await env.api("POST", "/system/emergency-stop", headers=admin, json={"engaged": False})
    await env.api("POST", f"/missions/{mid}/cancel")


# ----------------------------------------------------------------------------- message bus
async def test_engine_talks_over_the_bus_and_messages_are_persisted_with_a_correlation_id(env: Env) -> None:
    t = await make_team(env, coders=2)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    msgs = (await env.api("GET", f"/messages?mission_id={m['id']}")).json()["messages"]
    kinds = {x["kind"] for x in msgs}
    assert kinds == {"direct", "broadcast"} and all(x["correlation_id"] == m["id"] for x in msgs)
    delegations = [x for x in msgs if x["sender_agent_id"] == t["manager"]["id"] and x["kind"] == "direct"]
    assert len(delegations) == 3 and all(x["content"].startswith("Task t") for x in delegations)
    reviews = [x for x in msgs if x["recipient_agent_id"] == t["reviewer"]["id"]]
    assert len(reviews) == 3 and reviews[0]["content"].startswith("Please review PR #")
    inbox = (await env.api("GET", f"/messages?agent_id={t['reviewer']['id']}")).json()["messages"]
    assert len(inbox) >= 4  # three review requests plus the broadcast
    assert (await env.api("GET", f"/messages?mission_id={m['id']}&after={time.time() + 100}")).json()["messages"] == []
    evs = (await env.api("GET", f"/runs/{d['mission']['run_id']}/events?limit=2000")).json()["events"]
    assert sum(1 for e in evs if e["event_type"] == "message.sent") == len(msgs)


async def test_owner_directive_is_stored_and_reaches_the_next_worker_prompt(env: Env) -> None:
    from app.workforce import prompts as P

    from .fakes_team import FuncConnection

    t = await make_team(env, coders=1)
    conn = FuncConnection(lambda u, _s: None)

    async def build(_s: Any, _r: Any) -> FuncConnection:
        return conn

    env.c.workforce.d.build_connection = build
    m = await new_mission(env, t["team"]["id"])
    await detail(env, m["id"])
    sent = await env.api(
        "POST",
        "/messages",
        json={"kind": "topic", "topic": f"mission:{m['id']}", "content": "Use type hints everywhere"},
    )
    assert sent.status_code == 201 and sent.json()["sender_user_id"] and sent.json()["mission_id"] == m["id"]
    await env.api("POST", f"/missions/{m['id']}/approve-plan")
    await drive(env, m["id"])
    worker_prompts = [p for p in conn.prompts if p.startswith(P.WORKER)]
    assert worker_prompts and all("Owner directives: Use type hints everywhere" in p for p in worker_prompts)


async def test_bus_authorization_for_agents_and_users(env: Env) -> None:
    from app.services import bus as bus_svc

    t1 = await make_team(env, coders=1)
    t2 = await make_team(env, coders=1)
    m1 = await new_mission(env, t1["team"]["id"])
    org = await owner_org_id(env)
    a1, a2 = t1["coders"][0]["id"], t2["coders"][0]["id"]
    loner = await env.make_agent(name="Loner")

    async def send(**kw: Any) -> Any:
        async with env.c.db.session() as s:
            try:
                return await bus_svc.send(s, None, org=org, **kw)
            except Exception as exc:
                return exc

    ok = await send(kind="direct", sender_agent_id=a1, recipient_agent_id=t1["manager"]["id"], content="hi")
    assert getattr(ok, "kind", "") == "direct"
    code = lambda r: getattr(r, "code", "ok")  # noqa: E731
    assert (
        code(await send(kind="direct", sender_agent_id=a1, recipient_agent_id=a2, content="hi")) == "no_shared_team"
    )  # different team
    assert (
        code(await send(kind="direct", sender_agent_id=loner["id"], recipient_agent_id=a1, content="hi"))
        == "sender_not_in_team"
    )
    assert (
        code(await send(kind="topic", sender_agent_id=a2, topic=f"mission:{m1['id']}", content="hi"))
        == "not_in_mission"
    )
    assert code(await send(kind="topic", sender_agent_id=a1, topic=f"mission:{m1['id']}", content="hi")) == "ok"
    assert code(await send(kind="topic", sender_agent_id=a1, topic="general", content="hi")) == "topic_forbidden"
    assert code(await send(kind="topic", sender_agent_id=a1, topic="bad topic!", content="hi")) == "invalid_topic"
    assert code(await send(kind="broadcast", sender_agent_id=a2, mission_id=m1["id"], content="hi")) == "not_in_mission"
    assert code(await send(kind="broadcast", sender_agent_id=a1, mission_id=m1["id"], content="hi")) == "ok"
    assert code(await send(kind="direct", sender_agent_id=a1, content="hi")) == "no_recipient"
    assert (
        code(await send(kind="direct", sender_agent_id=a1, recipient_agent_id=t1["manager"]["id"], content="  "))
        == "invalid_content"
    )
    assert (
        code(await send(kind="direct", sender_agent_id=a1, recipient_agent_id=t1["manager"]["id"], content="x" * 8001))
        == "invalid_content"
    )
    assert code(await send(kind="shout", sender_agent_id=a1, content="hi")) == "invalid_kind"
    assert code(await send(kind="direct", recipient_agent_id=a1, content="hi")) == "no_sender"
    r = await env.api(
        "POST",
        "/messages",
        json={"kind": "direct", "recipient_agent_id": a1, "content": "Do it", "mission_id": "mis_nope"},
    )
    assert r.status_code == 404
    await env.api("POST", f"/missions/{m1['id']}/cancel")


# ----------------------------------------------------------------------------- misc API
async def test_org_map_dashboard_and_pull_request_detail(env: Env) -> None:
    t = await make_team(env, coders=2)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    om = (await env.api("GET", "/org-map")).json()
    assert len(om["teams"]) == 1 and len(om["agents"]) == 4 and om["connections"][0]["kind"] == "custom"
    assert om["active_missions"][0]["id"] == m["id"] and {a["connection_id"] for a in om["agents"]} == {
        t["connection"]["id"]
    }
    d = await drive(env, m["id"])
    dash = (await env.api("GET", "/dashboard")).json()
    assert (
        dash["missions_total"] == 1
        and dash["missions_by_status"] == {"completed": 1}
        and dash["pull_requests_merged"] == 3
        and dash["pull_requests_open"] == 0
    )
    pr = (await env.api("GET", f"/pull-requests/{d['pull_requests'][0]['id']}")).json()
    assert (
        pr["pull_request"]["status"] == "merged"
        and "diff --git" in pr["diff"]
        and pr["reviews"][0]["verdict"] == "approve"
    )
    listed = (await env.api("GET", f"/pull-requests?mission_id={m['id']}&status=merged")).json()["pull_requests"]
    assert len(listed) == 3
    assert (await env.api("GET", "/pull-requests/pr_missing")).status_code == 404
    assert (await env.api("GET", "/missions/mis_missing")).status_code == 404


async def test_mission_run_is_visible_in_the_run_timeline_with_the_software_team_source(env: Env) -> None:
    t = await make_team(env)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    run = (await env.api("GET", f"/runs/{d['mission']['run_id']}")).json()["run"]
    assert run["status"] == "completed" and run["output"] == d["mission"]["summary"]
    evs = (await env.api("GET", f"/runs/{run['id']}/events?limit=2000")).json()["events"]
    assert (
        {e["source_runtime"] for e in evs} == {"software_team"}
        and evs[0]["event_type"] == "run.created"
        and evs[-1]["event_type"] in ("run.completed", "message.sent")
    )
    types = {e["event_type"] for e in evs}
    assert {
        "task.created",
        "task.assigned",
        "task.started",
        "task.completed",
        "pr.opened",
        "pr.reviewed",
        "pr.merged",
        "agent.delegated",
        "plan.proposed",
    } <= types
    from app.runtimes.base import UnsupportedOperation
    from app.workforce.runtime import SoftwareTeamRuntime

    rt = SoftwareTeamRuntime(env.c.workforce, env.c.db)
    caps = await rt.capabilities()
    assert caps.pause and caps.cancel and caps.resume and not caps.native_tools
    assert (await rt.get_state(run["id"])).status == "completed"
    import pytest

    with pytest.raises(UnsupportedOperation):
        await rt.pause(run["id"])


async def test_mission_payload_has_every_field_the_frontend_schema_requires(env: Env) -> None:
    t = await make_team(env)
    m = await new_mission(env, t["team"]["id"])
    expected = {
        "id",
        "team_id",
        "title",
        "objective",
        "status",
        "auto_approve_plan",
        "limits",
        "plan_warnings",
        "plan_revision",
        "clarification",
        "run_id",
        "summary",
        "error",
        "repo_path",
        "pause_reason",
        "formation",
        "formed",
        "import",
        "exported",
        "integration_failure",
        "squad_reports",
        "conversation_id",
        "replans",
        "created_at",
        "started_at",
        "finished_at",
    }
    assert set(m) == expected
    assert m["repo_path"].endswith(m["id"])  # the workspace the owner can open in an IDE
    assert set((await detail(env, m["id"]))["mission"]) == expected
    await env.api("POST", f"/missions/{m['id']}/cancel")
