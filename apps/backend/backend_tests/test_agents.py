from __future__ import annotations

from .conftest import Env, add_user


async def test_every_save_creates_an_immutable_version(env: Env) -> None:
    agent = await env.make_agent(name="V")
    assert agent["current_version"] == 1

    spec = {
        **agent["spec"],
        "instructions": "Be very brief.",
        "limits": {"max_steps": 3, "timeout_s": 60, "max_tool_calls": 2},
    }
    v2 = (await env.api("PUT", f"/agents/{agent['id']}", json={"spec": spec, "note": "shorter"})).json()
    assert v2["current_version"] == 2 and v2["spec"]["limits"]["max_steps"] == 3

    same = (await env.api("PUT", f"/agents/{agent['id']}", json={"spec": spec})).json()
    assert same["current_version"] == 2  # nothing changed: no new version

    versions = (await env.api("GET", f"/agents/{agent['id']}/versions")).json()["versions"]
    assert [v["version"] for v in versions] == [2, 1]
    assert versions[1]["spec"]["instructions"] == "Be brief."  # the old version is untouched
    assert versions[0]["note"] == "shorter"

    diff = (await env.api("GET", f"/agents/{agent['id']}/diff", params={"a": 1, "b": 2})).json()["changes"]
    assert {c["field"] for c in diff} == {"instructions", "limits"}
    assert next(c for c in diff if c["field"] == "instructions") == {
        "field": "instructions",
        "before": "Be brief.",
        "after": "Be very brief.",
    }


async def test_runs_reference_the_version_they_started_with(env: Env) -> None:
    from .fakes import ScriptedConnection

    conn = (await env.api("POST", "/connections", json={"kind": "local", "name": "o", "config": {"model": "m"}})).json()
    agent = await env.make_agent(connection_id=conn["id"])
    env.use(ScriptedConnection(["FINAL: ok"]))
    _, run_id = await env.chat(agent["id"], "hi")
    await env.wait_run(run_id)
    await env.api(
        "PUT",
        f"/agents/{agent['id']}",
        json={"spec": {**agent["spec"], "instructions": "changed", "connection_id": conn["id"]}},
    )
    detail = (await env.api("GET", f"/runs/{run_id}")).json()["run"]
    versions = (await env.api("GET", f"/agents/{agent['id']}/versions")).json()["versions"]
    v1 = next(v for v in versions if v["version"] == 1)
    assert detail["agent_version_id"] == v1["id"]


async def test_clone_disable_and_delete(env: Env) -> None:
    agent = await env.make_agent(name="Original", avatar_color="#ff8800")
    clone = (await env.api("POST", f"/agents/{agent['id']}/clone")).json()
    assert clone["id"] != agent["id"] and clone["name"] == "Original (copy)" and clone["current_version"] == 1
    assert clone["spec"]["avatar_color"] == "#ff8800"

    off = (await env.api("POST", f"/agents/{agent['id']}/enabled", json={"enabled": False})).json()
    assert off["enabled"] is False and off["current_version"] == 1  # enabling is not a configuration change
    conv = (await env.api("POST", "/conversations", json={"agent_id": agent["id"]})).json()
    blocked = await env.api("POST", f"/conversations/{conv['id']}/messages", json={"text": "hi"})
    assert blocked.status_code == 409 and blocked.json()["detail"]["code"] == "agent_disabled"

    assert (await env.api("DELETE", f"/agents/{agent['id']}")).status_code == 204
    assert (await env.api("GET", f"/agents/{agent['id']}")).status_code == 404
    assert len((await env.api("GET", "/agents")).json()["agents"]) == 1


async def test_validation(env: Env) -> None:
    assert (await env.api("POST", "/agents", json={"name": ""})).status_code == 422
    assert (await env.api("POST", "/agents", json={"name": "x", "avatar_color": "red"})).status_code == 422
    assert (await env.api("POST", "/agents", json={"name": "x", "limits": {"max_steps": 0}})).status_code == 422
    unknown = await env.api("POST", "/agents", json={"name": "x", "tools": ["rm_rf"]})
    assert unknown.status_code == 422 and unknown.json()["detail"]["code"] == "unknown_tool"
    bad_approval = await env.api(
        "POST", "/agents", json={"name": "x", "tools": ["calculator"], "approval_tools": ["http_get"]}
    )
    assert bad_approval.status_code == 422
    no_conn = await env.api("POST", "/agents", json={"name": "x", "connection_id": "conn_missing"})
    assert no_conn.status_code == 422 and no_conn.json()["detail"]["code"] == "invalid_connection"


async def test_chat_needs_a_connection(env: Env) -> None:
    agent = await env.make_agent()
    conv = (await env.api("POST", "/conversations", json={"agent_id": agent["id"]})).json()
    r = await env.api("POST", f"/conversations/{conv['id']}/messages", json={"text": "hi"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_connection"


async def test_changes_are_audited(env: Env) -> None:
    agent = await env.make_agent()
    await env.api("PUT", f"/agents/{agent['id']}", json={"spec": {**agent["spec"], "goal": "new"}})
    entries = (await env.api("GET", "/audit")).json()["entries"]
    actions = [e["action"] for e in entries]
    assert "agent.create" in actions and "agent.update" in actions
    assert add_user  # keep import used for later fixtures
