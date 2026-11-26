from __future__ import annotations

from .conftest import Env, add_user, owner_org_id


async def _seed_a(env: Env) -> dict[str, str]:
    agent = await env.make_agent(name="Secret agent of org A")
    conv = (await env.api("POST", "/conversations", json={"agent_id": agent["id"]})).json()
    return {"agent": agent["id"], "conv": conv["id"]}


async def test_user_of_org_b_cannot_see_or_touch_org_a(env: Env) -> None:
    a = await _seed_a(env)
    hb = await add_user(env, email="b@example.com", role="owner", org_name="Org B")

    assert (await env.api("GET", "/agents", headers=hb)).json()["agents"] == []
    assert (await env.api("GET", f"/agents/{a['agent']}", headers=hb)).status_code == 404
    assert (
        await env.api("PUT", f"/agents/{a['agent']}", headers=hb, json={"spec": {"name": "hijacked"}})
    ).status_code == 404
    assert (await env.api("DELETE", f"/agents/{a['agent']}", headers=hb)).status_code == 404
    assert (await env.api("POST", f"/agents/{a['agent']}/clone", headers=hb)).status_code == 404
    assert (await env.api("GET", f"/agents/{a['agent']}/versions", headers=hb)).status_code == 404
    assert (await env.api("GET", f"/conversations/{a['conv']}", headers=hb)).status_code == 404
    assert (
        await env.api("POST", f"/conversations/{a['conv']}/messages", headers=hb, json={"text": "hi"})
    ).status_code == 404
    assert (await env.api("POST", "/conversations", headers=hb, json={"agent_id": a["agent"]})).status_code == 404
    assert (await env.api("GET", "/conversations", headers=hb)).json()["conversations"] == []
    assert (await env.api("GET", "/dashboard", headers=hb)).json()["agents"] == 0
    # Org A still has everything.
    assert len((await env.api("GET", "/agents")).json()["agents"]) == 1


async def test_org_b_cannot_see_runs_events_approvals_or_connections(env: Env) -> None:
    from .fakes import ScriptedConnection

    agent = await env.make_agent(name="A", tools=["calculator"])
    env.use(ScriptedConnection(["FINAL: done"]))
    # A direct connection row is needed for runs; create a local one for org A.
    conn = (
        await env.api("POST", "/connections", json={"kind": "local", "name": "ollama", "config": {"model": "m"}})
    ).json()
    updated = await env.api(
        "PUT", f"/agents/{agent['id']}", json={"spec": {**agent["spec"], "connection_id": conn["id"]}}
    )
    assert updated.status_code == 200
    _, run_id = await env.chat(agent["id"], "hello")
    await env.wait_run(run_id)

    hb = await add_user(env, email="b@example.com", role="owner", org_name="Org B")
    assert (await env.api("GET", f"/runs/{run_id}", headers=hb)).status_code == 404
    assert (await env.api("GET", f"/runs/{run_id}/events", headers=hb)).status_code == 404
    assert (await env.api("POST", f"/runs/{run_id}/cancel", headers=hb)).status_code == 404
    assert (await env.api("GET", "/runs", headers=hb)).json()["runs"] == []
    assert (await env.api("GET", "/connections", headers=hb)).json()["connections"] == []
    assert (await env.api("GET", f"/connections/{conn['id']}/status", headers=hb)).status_code == 404
    assert (await env.api("PATCH", f"/connections/{conn['id']}", headers=hb, json={"name": "x"})).status_code == 404
    assert (await env.api("DELETE", f"/connections/{conn['id']}", headers=hb)).status_code == 404
    # B cannot point its own agent at A's connection either.
    r = await env.api("POST", "/agents", headers=hb, json={"name": "B agent", "connection_id": conn["id"]})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "invalid_connection"


async def test_roles_are_enforced_in_the_service_layer(env: Env) -> None:
    org = await owner_org_id(env)
    viewer = await add_user(env, email="v@example.com", role="viewer", org_id=org)
    member = await add_user(env, email="m@example.com", role="member", org_id=org)
    admin = await add_user(env, email="ad@example.com", role="admin", org_id=org)
    agent = await env.make_agent(name="shared")

    # Viewer: read only.
    assert (await env.api("GET", "/agents", headers=viewer)).status_code == 200
    assert (await env.api("POST", "/agents", headers=viewer, json={"name": "x"})).status_code == 403
    assert (await env.api("POST", "/conversations", headers=viewer, json={"agent_id": agent["id"]})).status_code == 403
    assert (await env.api("GET", "/audit", headers=viewer)).status_code == 403
    # Member: can build agents and chat, but cannot manage connections, settings or read the audit log.
    assert (await env.api("POST", "/agents", headers=member, json={"name": "m-agent"})).status_code == 201
    assert (await env.api("POST", "/conversations", headers=member, json={"agent_id": agent["id"]})).status_code == 201
    assert (
        await env.api(
            "POST", "/connections", headers=member, json={"kind": "local", "name": "n", "config": {"model": "m"}}
        )
    ).status_code == 403
    assert (
        await env.api("PUT", "/connections/settings/api", headers=member, json={"enabled": True})
    ).status_code == 403
    assert (await env.api("GET", "/audit", headers=member)).status_code == 403
    # Admin: connections, settings and audit.
    assert (
        await env.api(
            "POST", "/connections", headers=admin, json={"kind": "local", "name": "n", "config": {"model": "m"}}
        )
    ).status_code == 201
    assert (await env.api("GET", "/audit", headers=admin)).status_code == 200
    assert (await env.api("PUT", "/connections/settings/api", headers=admin, json={"enabled": True})).status_code == 200
