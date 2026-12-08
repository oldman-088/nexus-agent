"""The provider status view: reachable is not the same as worked (MOCK/fake connections; no real provider is asked)."""

from __future__ import annotations

from typing import Any

from .conftest import Env
from .fakes import ScriptedConnection
from .test_runtime import setup_agent


async def conn(env: Env, name: str, kind: str = "custom", **cfg: Any) -> dict[str, Any]:
    config = {"engine": "demo", **cfg} if kind == "custom" else cfg
    r = await env.api("POST", "/connections", json={"kind": kind, "name": name, "config": config})
    assert r.status_code in (200, 201), r.text
    return r.json()  # type: ignore[no-any-return]


async def overview(env: Env) -> dict[str, dict[str, Any]]:
    rows = (await env.api("GET", "/connections/overview")).json()["connections"]
    return {r["name"]: r for r in rows}


async def test_a_connection_that_was_never_checked_is_untested_and_claims_nothing(env: Env) -> None:
    await conn(env, "Never checked")
    row = (await overview(env))["Never checked"]
    assert row["state"] == "untested" and row["last_check_at"] is None and row["last_ok_at"] is None
    assert row["latency_ms"] is None and row["worked"] == {"successes": 0, "last_success_at": None}


async def test_a_check_records_the_state_the_time_and_the_latency(env: Env) -> None:
    c = await conn(env, "Demo")
    row = (await env.api("POST", f"/connections/{c['id']}/check")).json()
    assert row["state"] == "connected" and row["last_check_at"] and row["last_ok_at"] and row["latency_ms"] is not None
    assert (await overview(env))["Demo"]["state"] == "connected"  # stored: the overview itself asks nobody


async def test_an_unreachable_connection_is_offline_and_keeps_the_last_good_time(env: Env) -> None:
    c = await conn(env, "Local", kind="local", base_url="http://127.0.0.1:9", model="m")
    row = (await env.api("POST", f"/connections/{c['id']}/check")).json()
    assert row["state"] == "offline" and row["last_ok_at"] is None and row["latency_ms"] is None
    assert row["group"] == "local" and row["model"] == "m"


async def test_reachable_is_not_the_same_as_worked(env: Env) -> None:
    a = await conn(env, "Checked only")
    await env.api("POST", "/connections/check")
    row = (await overview(env))["Checked only"]
    assert row["state"] == "connected" and row["worked"]["successes"] == 0 and row["worked"]["last_success_at"] is None
    assert a["id"] == row["id"]


async def test_a_real_completed_run_counts_as_worked(env: Env) -> None:
    fake = ScriptedConnection(["FINAL: hi"])
    agent = await setup_agent(env, fake)
    _, run_id = await env.chat(agent["id"], "hello")
    await env.wait_run(run_id)
    used = next(r for r in (await overview(env)).values() if r["agents"])
    assert used["agents"][0]["id"] == agent["id"]
    assert used["worked"]["successes"] == 1 and used["worked"]["last_success_at"]
    assert used["state"] == "untested"  # it worked, yet nobody ever checked it: the two facts stay separate


async def test_each_connection_lists_its_agents_and_the_backups_the_owner_configured(env: Env) -> None:
    main, spare = await conn(env, "Main"), await conn(env, "Spare")
    agent = await env.make_agent(name="Worker", connection_id=main["id"], fallback_connection_ids=[spare["id"]])
    await env.api("POST", "/connections/check")
    rows = await overview(env)
    assert [a["id"] for a in rows["Main"]["agents"]] == [agent["id"]]
    assert [x["name"] for x in rows["Main"]["alternatives"]] == ["Spare"] and rows["Main"]["alternatives"][0][
        "state"
    ] == "connected"
    assert [a["name"] for a in rows["Spare"]["fallback_for"]] == ["Worker"] and rows["Spare"]["agents"] == []


async def test_connections_are_grouped_local_api_and_browser(env: Env) -> None:
    await conn(env, "A", kind="local", base_url="http://127.0.0.1:9", model="m")
    await conn(env, "B")
    groups = [r["group"] for r in (await env.api("GET", "/connections/overview")).json()["connections"]]
    assert groups == sorted(groups, key=["local", "api", "browser_bridge", "other"].index)


async def test_a_simulator_never_counts_as_a_real_success(env: Env) -> None:
    from .team_helpers import drive, make_team, new_mission

    t = await make_team(env, coders=1)  # its connection is the built-in demo model
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    assert (await drive(env, m["id"]))["mission"]["status"] == "completed"
    row = (await overview(env))["Demo"]
    assert row["is_mock"] is True
    assert row["worked"] == {"successes": 0, "last_success_at": None}  # nothing real happened
    assert row["simulated"]["successes"] > 0  # kept apart, so the screen can say "simulated"


async def test_empty_and_hand_declared_answers_do_not_count_as_real_task_success(env: Env) -> None:
    from app.core.ids import new_id
    from app.db.models import ExternalOperation

    from .conftest import owner_org_id

    real = await conn(env, "Real", kind="local", base_url="http://127.0.0.1:1", model="m")
    org = await owner_org_id(env)

    def op(key: str, chars: int, resolved_by: str | None) -> ExternalOperation:
        return ExternalOperation(
            id=new_id("xop"),
            organization_id=org,
            op_key=key,
            kind="model_call",
            target=real["id"],
            status="succeeded",
            idempotency="stateless",
            output="x" * chars,
            output_chars=chars,
            resolved_by=resolved_by,
            history=[],
        )

    async with env.c.db.session() as s:
        s.add_all([op("k1", 12, None), op("k2", 0, None), op("k3", 12, "user_owner"), op("k4", 5, None)])
        await s.commit()
    row = (await overview(env))["Real"]
    assert row["is_mock"] is False and row["worked"]["successes"] == 2  # only k1 and k4


async def test_the_age_of_the_last_check_is_reported_and_an_old_one_is_stale(env: Env) -> None:
    from app.db.models import ProviderConnection

    c = await conn(env, "Aging")
    row = (await overview(env))["Aging"]
    assert row["last_check_age_s"] is None and row["stale"] is True  # never checked
    await env.api("POST", f"/connections/{c['id']}/check")
    row = (await overview(env))["Aging"]
    assert row["last_check_age_s"] is not None and row["last_check_age_s"] < 60 and row["stale"] is False
    async with env.c.db.session() as s:
        r = await s.get(ProviderConnection, c["id"])
        assert r is not None
        r.last_check_at = (r.last_check_at or 0) - 3600
        await s.commit()
    row = (await overview(env))["Aging"]
    assert row["last_check_age_s"] >= 3600 and row["stale"] is True and row["state"] == "connected"
