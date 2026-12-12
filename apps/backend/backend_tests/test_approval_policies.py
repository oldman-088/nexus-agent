"""Phase 2: configurable approval policies (auto / human / disabled).

MOCK tests: a scripted demo model plays the agents.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
import pytest
from app.services import policies

from .conftest import Env, add_user, owner_org_id
from .fakes import ScriptedConnection
from .team_helpers import detail, drive, events, make_team, new_mission
from .test_runtime import action, setup_agent


async def put(env: Env, **policy: str) -> Any:
    return await env.api("PUT", "/approval-policies", json={"policies": policy})


async def pending(env: Env, tool: str | None = None) -> list[dict[str, Any]]:
    rows = (await env.api("GET", "/approvals")).json()["approvals"]
    return [a for a in rows if tool is None or a["tool"] == tool]


async def wait_for(env: Env, mission_id: str, predicate: Any, wait_s: float = 40.0) -> dict[str, Any]:
    deadline = time.monotonic() + wait_s
    d: dict[str, Any] = {}
    while time.monotonic() < deadline:
        d = await detail(env, mission_id)
        if predicate(d):
            return d
        await asyncio.sleep(0.05)
    raise AssertionError(f"condition never met; mission is {d['mission']['status']}")


# ------------------------------------------------------------------------------------------ the settings themselves
def test_unknown_or_invalid_stored_values_fall_back_to_human() -> None:
    assert policies.clean(None) == policies.DEFAULT
    assert policies.clean({"merge_main": "yolo", "nope": "auto", "plan": "auto"}) == {
        **policies.DEFAULT,
        "plan": "auto",
    }
    assert policies.clean({"tools_high_risk": "auto"})["tools_high_risk"] == "human"  # never automatic, even if stored
    assert set(policies.DEFAULT.values()) == {"human"}


async def test_defaults_are_all_human_and_changes_are_validated_and_audited(env: Env) -> None:
    got = (await env.api("GET", "/approval-policies")).json()
    assert set(got["policies"].values()) == {"human"} and got["policies"]["merge_main"] == "human"
    assert "auto" not in got["allowed"]["tools_high_risk"]
    assert (await put(env, merge_main="sometimes")).status_code == 422
    assert (await put(env, bogus="auto")).status_code == 422
    r = await put(env, tools_high_risk="auto")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "policy_not_allowed"
    assert (await env.api("GET", "/approval-policies")).json()["policies"]["merge_main"] == "human"  # nothing changed
    assert (await put(env, merge_main="auto")).json()["policies"]["merge_main"] == "auto"
    audit = (await env.api("GET", "/audit")).json()
    rows = [a for a in audit.get("entries", audit.get("audit", [])) if a["action"] == "approval_policy.update"]
    assert rows and rows[0]["details"] == {"category": "merge_main", "from": "human", "to": "auto"}


async def test_only_owners_and_admins_can_change_policies(env: Env) -> None:
    org = await owner_org_id(env)
    for role in ("member", "viewer"):
        who = await add_user(env, email=f"{role}@example.com", role=role, org_id=org)
        assert (
            await env.api("PUT", "/approval-policies", headers=who, json={"policies": {"merge_main": "auto"}})
        ).status_code == 403
        assert (await env.api("GET", "/approval-policies", headers=who)).status_code == 200
    assert (await env.api("GET", "/approval-policies")).json()["policies"]["merge_main"] == "human"


# ------------------------------------------------------------------------------------------ merging into main
async def test_main_branch_merge_waits_for_a_human_by_default(env: Env) -> None:
    t = await make_team(env, coders=2)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await wait_for(env, m["id"], lambda x: len([p for p in x["pull_requests"] if p["status"] == "approved"]) >= 1)
    deadline = time.monotonic() + 40  # git looks for conflicts between the review and the request
    while not await pending(env, "merge_pr") and time.monotonic() < deadline:  # noqa: ASYNC110
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.5)  # asked, and still not merged a moment later
    assert any(a["tool"] == "merge_pr" for a in await pending(env))  # still waiting for the owner
    assert not any(p["merge_commit"] for p in (await detail(env, m["id"]))["pull_requests"])
    await env.api("POST", f"/missions/{m['id']}/cancel")
    assert d["mission"]["status"] != "completed"


async def test_auto_merge_completes_without_a_human_and_leaves_the_same_records(env: Env) -> None:
    assert (await put(env, merge_main="auto")).status_code == 200
    t = await make_team(env, coders=2)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"], approve_tools=False)  # nobody approves anything
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert not await pending(env)
    assert all(p["status"] == "merged" and p["merge_commit"] for p in d["pull_requests"])
    approvals = (await env.api("GET", "/approvals?status=approved")).json()["approvals"]
    merges = [a for a in approvals if a["tool"] == "merge_pr"]
    assert len(merges) == 3 and all("policy" in a["reason"] for a in merges)
    evs = await events(env, d["mission"]["run_id"])
    for pr in d["pull_requests"]:
        req = next(
            e for e in evs if e["event_type"] == "approval.requested" and e["payload"]["input"]["pr"] == pr["number"]
        )
        ok = next(
            e
            for e in evs
            if e["event_type"] == "approval.approved" and e["payload"]["approval_id"] == req["payload"]["approval_id"]
        )
        merged = next(e for e in evs if e["event_type"] == "pr.merged" and e["payload"]["number"] == pr["number"])
        assert req["sequence"] < ok["sequence"] < merged["sequence"]  # the usual order is kept


async def test_disabled_merge_never_merges(env: Env) -> None:
    assert (await put(env, merge_main="disabled")).status_code == 200
    t = await make_team(env, coders=1)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"], approve_tools=False, until=("failed", "completed", "cancelled"))
    assert d["mission"]["status"] == "failed"
    assert not any(p["merge_commit"] for p in d["pull_requests"]) and all(
        p["status"] != "merged" for p in d["pull_requests"]
    )
    assert any(t["error"] and t["error"]["code"] == "MERGE_DISABLED" for t in d["tasks"])
    assert not [a for a in (await env.api("GET", "/approvals?status=")).json()["approvals"] if a["tool"] == "merge_pr"]


async def test_changing_the_policy_back_makes_it_wait_again(env: Env) -> None:
    await put(env, merge_main="auto")
    await put(env, merge_main="human")
    t = await make_team(env, coders=1)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    await wait_for(env, m["id"], lambda x: any(p["status"] == "approved" for p in x["pull_requests"]))
    await asyncio.sleep(0.5)
    assert any(a["tool"] == "merge_pr" for a in await pending(env))
    await env.api("POST", f"/missions/{m['id']}/cancel")


# ------------------------------------------------------------------------------------------ plan approval
async def test_plan_policy_auto_skips_the_plan_approval_and_disabled_blocks_missions(env: Env) -> None:
    t = await make_team(env, coders=1)
    await put(env, plan="auto", merge_main="auto")
    m = await new_mission(env, t["team"]["id"])  # no auto_approve_plan flag
    d = await drive(env, m["id"], approve_plan=False, approve_tools=False)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    await put(env, plan="disabled")
    r = await env.api("POST", "/missions", json={"team_id": t["team"]["id"], "title": "x", "objective": "y"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "operation_disabled"
    await put(env, plan="human")
    again = await new_mission(env, t["team"]["id"])
    waiting = await wait_for(env, again["id"], lambda x: x["mission"]["status"] == "awaiting_plan_approval")
    assert waiting["mission"]["status"] == "awaiting_plan_approval"  # back to asking the owner


# ------------------------------------------------------------------------------------------ tools in chats
def mock_http(monkeypatch: pytest.MonkeyPatch) -> None:
    real = httpx.AsyncClient
    monkeypatch.setattr(
        "app.tools.registry.httpx.AsyncClient",
        lambda **kw: real(
            transport=httpx.MockTransport(
                lambda r: httpx.Response(200, text="hello", headers={"content-type": "text/plain"})
            ),
            **kw,
        ),
    )


async def http_agent(env: Env) -> dict[str, Any]:
    fake = ScriptedConnection([action("http_get", url="http://127.0.0.1:4500/p"), "FINAL: done."])
    return await setup_agent(
        env, fake, tools=["http_get"], tool_config={"http_get": {"allowed_hosts": ["127.0.0.1:4500"]}}
    )


async def test_medium_risk_tool_still_waits_by_default(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    mock_http(monkeypatch)
    agent = await http_agent(env)
    _, run_id = await env.chat(agent["id"], "go")
    run = await env.wait_run(run_id, "waiting_approval")
    assert run["pending"]["kind"] == "approval"


async def test_disabled_tool_policy_blocks_the_call_but_the_run_goes_on(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_http(monkeypatch)
    assert (await put(env, tools_high_risk="disabled")).status_code == 200
    agent = await http_agent(env)
    _, run_id = await env.chat(agent["id"], "go")
    run = await env.wait_run(run_id)
    assert run["status"] == "completed"
    failed = [e for e in await env.events(run_id) if e["event_type"] == "tool.execution.failed"]
    assert failed and failed[0]["payload"]["code"] == "disabled_by_policy"
    assert not await pending(env)


async def test_low_risk_tool_can_be_auto_approved_by_policy(env: Env) -> None:
    await put(env, tools_low_risk="auto")
    fake = ScriptedConnection([action("calculator", expression="6*7"), "FINAL: 42"])
    agent = await setup_agent(env, fake, tools=["calculator"], approval_tools=["calculator"])  # the agent asks about it
    _, run_id = await env.chat(agent["id"], "6*7?")
    run = await env.wait_run(run_id)
    assert run["status"] == "completed" and run["output"] == "42"
    approvals = (await env.api("GET", "/approvals?status=approved")).json()["approvals"]
    assert len(approvals) == 1 and approvals[0]["tool"] == "calculator" and "policy" in approvals[0]["reason"]


async def test_low_risk_tool_asks_the_owner_when_the_policy_is_human(env: Env) -> None:
    fake = ScriptedConnection([action("calculator", expression="6*7"), "FINAL: 42"])
    agent = await setup_agent(env, fake, tools=["calculator"], approval_tools=["calculator"])
    _, run_id = await env.chat(agent["id"], "6*7?")
    run = await env.wait_run(run_id, "waiting_approval")
    assert run["pending"]["kind"] == "approval"
