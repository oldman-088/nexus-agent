"""Phase 3: the manager chat drives missions. MOCK tests: a scripted demo model plays every agent."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from app.services import mission_chat

from .conftest import Env
from .team_helpers import detail, drive, make_team, new_mission
from .test_formation import analysis, make_org, scripted, use_func


async def conversation(env: Env, agent_id: str) -> str:
    r = await env.api("POST", "/conversations", json={"agent_id": agent_id})
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]  # type: ignore[no-any-return]


async def messages(env: Env, conv_id: str) -> list[dict[str, Any]]:
    return (await env.api("GET", f"/conversations/{conv_id}")).json()["messages"]  # type: ignore[no-any-return]


def reports(msgs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [m for m in msgs if (m.get("meta") or {}).get("kind") == "mission_report"]


async def reports_of(env: Env, conv_id: str, count: int = 1, wait_s: float = 10.0) -> list[dict[str, Any]]:
    """The report is saved a moment after the mission turns terminal: wait for it."""
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        got = reports(await messages(env, conv_id))
        if len(got) >= count:
            return got
        await asyncio.sleep(0.05)
    return reports(await messages(env, conv_id))


async def wait_for(env: Env, mission_id: str, status: str, wait_s: float = 40.0) -> dict[str, Any]:
    deadline = time.monotonic() + wait_s
    d: dict[str, Any] = {}
    while time.monotonic() < deadline:
        d = await detail(env, mission_id)
        if d["mission"]["status"] == status:
            return d
        await asyncio.sleep(0.05)
    raise AssertionError(f"never reached {status}; now {d['mission']['status']}")


async def test_mission_started_from_the_chat_is_linked_and_its_request_is_saved(env: Env) -> None:
    t = await make_team(env, coders=1)
    conv = await conversation(env, t["manager"]["id"])
    m = await new_mission(env, t["team"]["id"], objective="Build the greeter", conversation_id=conv)
    assert m["conversation_id"] == conv
    request = [x for x in await messages(env, conv) if (x.get("meta") or {}).get("kind") == "mission_request"]
    assert len(request) == 1 and request[0]["role"] == "user" and request[0]["content"] == "Build the greeter"
    assert request[0]["meta"]["mission_id"] == m["id"]
    other = await new_mission(env, t["team"]["id"])  # a mission not started from the chat
    assert other["conversation_id"] is None
    linked = (await env.api("GET", f"/missions?conversation_id={conv}")).json()["missions"]
    assert [x["id"] for x in linked] == [m["id"]]
    await env.api("POST", f"/missions/{m['id']}/cancel")
    await env.api("POST", f"/missions/{other['id']}/cancel")


async def test_a_conversation_with_somebody_outside_the_team_is_refused(env: Env) -> None:
    t = await make_team(env, coders=1)
    stranger = await env.make_agent(name="Stranger", connection_id=t["connection"]["id"], role="x")
    conv = await conversation(env, stranger["id"])
    r = await env.api(
        "POST", "/missions", json={"team_id": t["team"]["id"], "title": "t", "objective": "o", "conversation_id": conv}
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "conversation_not_in_team"
    r = await env.api(
        "POST",
        "/missions",
        json={"team_id": t["team"]["id"], "title": "t", "objective": "o", "conversation_id": "conv_nope"},
    )
    assert r.status_code == 404


async def test_the_final_report_lands_in_the_conversation_once(env: Env) -> None:
    t = await make_team(env, coders=2)
    conv = await conversation(env, t["manager"]["id"])
    m = await new_mission(env, t["team"]["id"], conversation_id=conv, auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed"
    got = await reports_of(env, conv)
    assert len(got) == 1 and got[0]["role"] == "assistant"
    text = got[0]["content"]
    assert "Greeter" in text and "✅ completed" in text and "### Team" in text and "### Tasks" in text
    assert all(task["key"] in text for task in d["tasks"]) and "PR #1 merged" in text
    # finishing the same mission again (a restart) adds nothing
    assert await mission_chat.post_report(env.c.db, m["id"]) is False
    assert len(reports(await messages(env, conv))) == 1


async def test_cancelled_and_failed_missions_report_too(env: Env) -> None:
    t = await make_team(env, coders=1)
    conv = await conversation(env, t["manager"]["id"])
    m = await new_mission(env, t["team"]["id"], conversation_id=conv)
    await wait_for(env, m["id"], "awaiting_plan_approval")
    await env.api("POST", f"/missions/{m['id']}/cancel")
    await wait_for(env, m["id"], "cancelled")
    got = await reports_of(env, conv)
    assert len(got) == 1 and "⏹ cancelled" in got[0]["content"]

    org = await make_org(env)
    conv2 = await conversation(env, org["agents"]["boss"]["id"])
    use_func(env, scripted(analysis("simple", ("cybersecurity", ["pentest"], 1))))
    f = await new_mission(env, org["team"]["id"], conversation_id=conv2, auto_approve_plan=True, formation="auto")
    await wait_for(env, f["id"], "failed")
    failed = await reports_of(env, conv2)
    assert len(failed) == 1 and "FORMATION_NO_WORKERS" in failed[0]["content"] and "❌ failed" in failed[0]["content"]


async def test_talking_to_the_manager_during_a_mission_neither_cancels_it_nor_hides_it(env: Env) -> None:
    t = await make_team(env, coders=1)
    conv = await conversation(env, t["manager"]["id"])
    m = await new_mission(env, t["team"]["id"], conversation_id=conv)  # waits for the plan approval
    await wait_for(env, m["id"], "awaiting_plan_approval")
    r = await env.api("POST", f"/conversations/{conv}/messages", json={"text": "how is it going?"})
    assert r.status_code == 202, r.text  # the chat is not blocked by the mission
    run = await env.wait_run(r.json()["run"]["id"])
    assert run["status"] == "completed"
    # the manager was told about the mission (the scripted model echoes what it was given)
    assert "Mission status" in run["output"] and "Greeter: awaiting_plan_approval" in run["output"]
    assert "waiting for the owner" in run["output"]
    # the mission is exactly where it was, and the owner can still carry it on
    assert (await detail(env, m["id"]))["mission"]["status"] == "awaiting_plan_approval"
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed"
    done = await env.api("POST", f"/conversations/{conv}/messages", json={"text": "thanks"})
    again = await env.wait_run(done.json()["run"]["id"])
    assert "Mission status" not in again["output"]  # nothing is running any more, so no note


async def test_missions_without_a_conversation_work_as_before(env: Env) -> None:
    t = await make_team(env, coders=1)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    assert m["conversation_id"] is None
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed"
