"""M4: the manager picks workers only among agents that exist, are enabled, have the skill, have a usable connection,
are reachable, are allowed to carry out tasks - and never gives real work to a demo (mock) model when told not to.

MOCK models only; no provider is contacted (the one 'offline' connection points at a closed local port)."""

from __future__ import annotations

from typing import Any

from app.workforce import formation as F

from .conftest import Env
from .team_helpers import detail, drive, new_mission
from .test_formation import analysis, scripted, use_func


def cand(name: str, **kw: Any) -> F.Candidate:
    return F.Candidate(name, name, roles={"backend"}, capabilities={"python"}, **kw)


NEED = F.Analysis("moderate", [F.Need("backend", ["python"], 3)])


# ---------------------------------------------------------------- the rule itself (pure)
def test_each_reason_an_agent_cannot_be_used_is_reported_separately() -> None:
    pool = [
        cand("ok"),
        cand("disabled", available=False, why_not="disabled"),
        cand("no_conn", available=False, why_not="no_connection"),
        cand("offline", state="offline"),
        cand("broken", state="error"),
        cand("denied", can_execute=False),
        cand("mock", mock=True),
    ]
    sel = F.select_workers(NEED, pool, max_workers=9, require_real=True)
    assert [p.agent_id for p in sel.picks] == ["ok"]
    assert {s["agent_id"]: s["reason"] for s in sel.skipped} == {
        "disabled": "disabled",
        "no_conn": "no_connection",
        "offline": "connection_offline",
        "broken": "connection_error",
        "denied": "not_permitted",
        "mock": "mock_connection",
    }


def test_a_demo_model_is_usable_unless_the_owner_requires_a_real_one() -> None:
    pool = [cand("mock", mock=True)]
    assert [p.agent_id for p in F.select_workers(NEED, pool, max_workers=9).picks] == ["mock"]
    sel = F.select_workers(NEED, pool, max_workers=9, require_real=True)
    assert sel.picks == [] and sel.skipped[0]["reason"] == "mock_connection"


def test_a_connection_nobody_checked_yet_is_not_called_broken() -> None:
    assert F.exclusion(cand("new", state="untested"), True) == ""
    assert F.exclusion(cand("up", state="connected"), True) == ""


def test_an_agent_without_the_skill_is_not_reported_as_skipped() -> None:
    other = F.Candidate("x", "x", roles={"writer"}, capabilities={"docs"}, mock=True)
    sel = F.select_workers(NEED, [other], max_workers=9, require_real=True)
    assert sel.skipped == [] and sel.missing[0]["role"] == "backend"


# ---------------------------------------------------------------- whole missions
async def org_with(env: Env, *, real_workers: int, demo_workers: int, demo_first: bool = False) -> dict[str, Any]:
    demo = (
        await env.api(
            "POST", "/connections", json={"kind": "custom", "name": "Demo", "config": {"engine": "demo", "delay_ms": 0}}
        )
    ).json()
    real = (
        await env.api(
            "POST",
            "/connections",
            json={"kind": "local", "name": "Local", "config": {"base_url": "http://127.0.0.1:9", "model": "m"}},
        )
    ).json()

    async def agent(name: str, conn: dict[str, Any]) -> dict[str, Any]:
        return await env.make_agent(name=name, connection_id=conn["id"], role=name)

    boss, rev = await agent("Boss", demo), await agent("Reviewer", demo)
    members = [
        {"agent_id": boss["id"], "role": "manager", "capabilities": ["planning"]},
        {"agent_id": rev["id"], "role": "reviewer", "capabilities": []},
    ]
    names: dict[str, str] = {}
    plan = [("Real", real, "real", real_workers), ("Demo", demo, "demo", demo_workers)]
    for label, conn, kind, count in plan[::-1] if demo_first else plan:
        for i in range(count):
            a = await agent(f"{label} {i}", conn)
            names[a["id"]] = kind
            members.append({"agent_id": a["id"], "role": "backend", "capabilities": ["python"]})
    r = await env.api(
        "POST", "/teams", json={"name": "Org", "pattern": "hierarchical", "limits": {}, "members": members}
    )
    assert r.status_code == 201, r.text
    return {"team": r.json(), "kinds": names, "real": real, "demo": demo}


async def mission(env: Env, org: dict[str, Any], **kw: Any) -> dict[str, Any]:
    use_func(env, scripted(analysis("moderate", ("backend", ["python"], 2))))
    m = await new_mission(
        env, org["team"]["id"], objective="Write a python function", auto_approve_plan=True, formation="auto", **kw
    )
    return await drive(env, m["id"], wait_s=150)


async def test_when_real_models_are_required_only_real_agents_get_tasks_and_the_skipped_are_listed(env: Env) -> None:
    org = await org_with(env, real_workers=1, demo_workers=2)
    d = await mission(env, org, limits={"require_real_model": 1})
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    formed = d["mission"]["formed"]
    assert [org["kinds"][w["agent_id"]] for w in formed["workers"]] == ["real"]
    assert {s["reason"] for s in formed["skipped"]} == {"mock_connection"} and len(formed["skipped"]) == 2
    conn = formed["workers"][0]["connection"]  # what the owner is shown: the provider it really runs on
    assert conn["mock"] is False and conn["provider"] and "model" in conn
    assert {org["kinds"].get(t["assigned_agent_id"]) for t in d["tasks"]} == {"real"}


async def test_when_only_demo_agents_exist_a_real_model_requirement_fails_clearly_and_says_why(env: Env) -> None:
    org = await org_with(env, real_workers=0, demo_workers=2)
    d = await mission(env, org, limits={"require_real_model": 1})
    assert d["mission"]["status"] == "failed"
    error = d["mission"]["error"]
    assert error["code"] == "FORMATION_NO_WORKERS"
    assert "mock_connection" in error["message"] and "Demo 0" in error["message"]


async def test_an_unreachable_connection_is_passed_over_but_a_demo_run_without_the_rule_still_works(env: Env) -> None:
    org = await org_with(env, real_workers=1, demo_workers=1)
    checked = await env.api("POST", f"/connections/{org['real']['id']}/check")
    assert checked.json()["state"] == "offline"  # the closed local port: a check, not a real provider
    d = await mission(env, org)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    formed = d["mission"]["formed"]
    assert [org["kinds"][w["agent_id"]] for w in formed["workers"]] == ["demo"]
    assert [w["connection"]["mock"] for w in formed["workers"]] == [True]  # a demo model is labelled as one
    assert [s["reason"] for s in formed["skipped"]] == ["connection_offline"]


async def test_the_final_report_says_when_a_demo_model_did_the_work(env: Env) -> None:
    org = await org_with(env, real_workers=0, demo_workers=1)
    d = await mission(env, org)
    assert d["mission"]["status"] == "completed"
    assert "built-in demo model" in d["mission"]["summary"] and "not a real AI" in d["mission"]["summary"]
    again = await detail(env, d["mission"]["id"])
    assert again["mission"]["formed"]["mock_workers"]


async def test_a_permanent_team_with_a_mock_member_is_not_given_that_member_when_real_is_required(env: Env) -> None:
    org = await org_with(env, real_workers=1, demo_workers=1, demo_first=True)  # the demo agent would be picked first
    use_func(env, scripted(analysis("moderate", ("backend", ["python"], 2))))
    m = await new_mission(
        env,
        org["team"]["id"],
        objective="Write a python function",
        auto_approve_plan=True,
        limits={"require_real_model": 1},
    )
    d = await drive(env, m["id"], wait_s=150)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert {org["kinds"].get(t["assigned_agent_id"]) for t in d["tasks"]} == {"real"}
