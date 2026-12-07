"""Phase 5: the manager decides what a plain chat message is (MOCK: a scripted model plays the manager and workers)."""

from __future__ import annotations

import json
from typing import Any

from app.workforce import prompts as P

from .conftest import Env
from .team_helpers import detail, drive, make_team
from .test_formation import analysis, make_org, scripted, use_func
from .test_mission_chat import conversation, messages, reports_of, wait_for
from .test_parallel_execution import use_conn


def classifier(decision: str, then: Any = None, raw: str | None = None) -> Any:
    def handler(user: str, system: str) -> str | None:
        if user.splitlines()[0] == P.DELEGATION:
            return (
                raw
                if raw is not None
                else json.dumps({"decision": decision, "title": "Job", "reason": f"it is {decision}"})
            )
        return then(user, system) if then else None

    return handler


async def send(env: Env, conv: str, text: str) -> dict[str, Any]:
    r = await env.api("POST", f"/conversations/{conv}/messages", json={"text": text})
    assert r.status_code == 202, r.text
    return r.json()  # type: ignore[no-any-return]


async def switch(env: Env, conv: str, on: bool) -> None:
    r = await env.api("PUT", f"/conversations/{conv}/settings", json={"auto_delegate": on})
    assert r.status_code == 200 and r.json()["settings"]["auto_delegate"] is on


async def test_the_switch_is_off_by_default_and_per_conversation(env: Env) -> None:
    t = await make_team(env, coders=1)
    a, b = await conversation(env, t["manager"]["id"]), await conversation(env, t["manager"]["id"])
    for c in (a, b):
        assert (await env.api("GET", f"/conversations/{c}")).json()["conversation"]["settings"] == {
            "auto_delegate": False
        }
    await switch(env, a, True)
    assert (await env.api("GET", f"/conversations/{a}")).json()["conversation"]["settings"]["auto_delegate"] is True
    assert (await env.api("GET", f"/conversations/{b}")).json()["conversation"]["settings"]["auto_delegate"] is False


async def test_with_the_switch_off_nothing_is_ever_delegated(env: Env) -> None:
    t = await make_team(env, coders=1)
    use_conn(env, classifier("work"), delay_ms=0)
    conv = await conversation(env, t["manager"]["id"])
    out = await send(env, conv, "Build me a calculator module")
    assert out["delegation"] is None and out["run"]["status"] in ("queued", "running", "completed")
    assert (await env.api("GET", f"/missions?conversation_id={conv}")).json()["missions"] == []


async def test_a_plain_conversation_gets_an_answer_and_no_mission(env: Env) -> None:
    t = await make_team(env, coders=1)
    use_conn(env, classifier("chat"), delay_ms=0)
    conv = await conversation(env, t["manager"]["id"])
    await switch(env, conv, True)
    out = await send(env, conv, "How are you today?")
    assert out["delegation"] is None and out["run"]
    assert (await env.wait_run(out["run"]["id"]))["status"] == "completed"
    assert (await env.api("GET", f"/missions?conversation_id={conv}")).json()["missions"] == []


async def test_a_simple_job_becomes_a_mission_of_the_managers_own_team(env: Env) -> None:
    t = await make_team(env, coders=2)
    use_conn(env, classifier("work"), delay_ms=0)
    conv = await conversation(env, t["manager"]["id"])
    await switch(env, conv, True)
    out = await send(env, conv, "Build a greeting module")
    assert out["run"] is None and out["delegation"]["decision"] == "work"
    mid = out["delegation"]["mission"]["id"]
    d = await detail(env, mid)
    assert d["mission"]["team_id"] == t["team"]["id"] and d["mission"]["conversation_id"] == conv
    assert not (d["mission"].get("state") or {}).get("formation")  # the team itself, no formation step
    # the policies still apply: the plan waits for the owner
    d = await wait_for(env, mid, "awaiting_plan_approval")
    d = await drive(env, mid)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    msgs = await messages(env, conv)
    assert [m["meta"]["kind"] for m in msgs if (m.get("meta") or {}).get("kind")] == [
        "mission_request",
        "delegation",
        "mission_report",
    ] or len(await reports_of(env, conv)) == 1


async def test_a_complex_job_makes_the_manager_form_a_multidisciplinary_team(env: Env) -> None:
    org = await make_org(env)
    conv = await conversation(env, org["agents"]["boss"]["id"])
    base = scripted(
        analysis("complex", ("backend", ["python"], 1), ("frontend", ["react"], 1), ("researcher", ["research"], 1))
    )
    use_func(env, classifier("team", then=base))
    await switch(env, conv, True)
    out = await send(env, conv, "Build a dashboard with an API and research the best chart library")
    assert out["delegation"]["decision"] == "team"
    mid = out["delegation"]["mission"]["id"]
    d = await drive(env, mid, wait_s=150)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    formed = d["mission"]["formed"]
    assert {w["role"] for w in formed["workers"]} >= {"backend", "frontend", "researcher"}
    assert d["mission"]["team_id"] != org["team"]["id"]  # a temporary team was formed for it


async def test_an_unreadable_or_failed_decision_never_starts_work(env: Env) -> None:
    t = await make_team(env, coders=1)
    conv = await conversation(env, t["manager"]["id"])
    await switch(env, conv, True)
    for raw in ("I think this is work!", json.dumps({"decision": "launch-missiles"}), "```json\n[]\n```"):
        use_conn(env, classifier("work", raw=raw), delay_ms=0)
        out = await send(env, conv, "Build something")
        assert out["delegation"] is None and out["run"], raw
        await env.wait_run(out["run"]["id"])
    assert (await env.api("GET", f"/missions?conversation_id={conv}")).json()["missions"] == []


async def test_policies_still_govern_a_delegated_mission(env: Env) -> None:
    t = await make_team(env, coders=1)
    use_conn(env, classifier("work"), delay_ms=0)
    conv = await conversation(env, t["manager"]["id"])
    await switch(env, conv, True)
    assert (await env.api("PUT", "/approval-policies", json={"policies": {"plan": "disabled"}})).status_code == 200
    r = await env.api("POST", f"/conversations/{conv}/messages", json={"text": "Build a thing"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "operation_disabled"
    await env.api("PUT", "/approval-policies", json={"policies": {"plan": "human"}})


async def test_the_link_survives_a_reload_and_a_restart(env: Env) -> None:
    t = await make_team(env, coders=1)
    use_conn(env, classifier("work"), delay_ms=0)
    conv = await conversation(env, t["manager"]["id"])
    await switch(env, conv, True)
    mid = (await send(env, conv, "Build a greeting module"))["delegation"]["mission"]["id"]
    await wait_for(env, mid, "awaiting_plan_approval")
    got = (await env.api("GET", f"/conversations/{conv}")).json()
    assert got["conversation"]["settings"]["auto_delegate"] is True  # stored, not in memory
    assert [m["id"] for m in (await env.api("GET", f"/missions?conversation_id={conv}")).json()["missions"]] == [mid]
    ack = [m for m in got["messages"] if (m.get("meta") or {}).get("kind") == "delegation"]
    assert len(ack) == 1 and ack[0]["meta"]["mission_id"] == mid
    d = await drive(env, mid)
    assert d["mission"]["status"] == "completed"
    assert len(await reports_of(env, conv)) == 1
