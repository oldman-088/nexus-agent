"""Per-agent retry policy, always inside the mission's own limits (MOCK models)."""

from __future__ import annotations

from typing import Any

from app.connections.base import ConnectionFailure
from app.core import retry_policy as rp
from app.workforce import prompts as P

from .conftest import Env
from .team_helpers import drive, events, make_team, new_mission
from .test_parallel_execution import plan, use_conn
from .test_provider_routing import mixed_team
from .test_task_states import Down, at


def test_the_agents_policy_is_clipped_to_the_missions_limits() -> None:
    lim = {"max_retries": 2, "retry_backoff_s": 1.0, "retry_backoff_max_s": 30}
    assert rp.effective({}, lim).max_retries == 2 and rp.effective({}, lim).retry_on == (
        "provider",
        "quality",
        "unknown",
    )
    assert rp.effective({"max_retries": 0}, lim).max_retries == 0
    assert rp.effective({"max_retries": 9}, lim).max_retries == 2  # never more than the mission allows
    assert rp.effective({"backoff_s": 500}, lim).backoff_s == 30  # nor a longer wait than the cap
    assert rp.effective({"retry_on": ["provider"]}, lim).allows("quality") is False
    assert rp.effective({"retry_on": ["permanent"]}, lim).retry_on == ()  # a permanent failure is never retryable


async def test_a_bad_policy_is_refused_when_saving(env: Env) -> None:
    conn = (
        await env.api("POST", "/connections", json={"kind": "custom", "name": "D", "config": {"engine": "demo"}})
    ).json()
    for bad in ({"retry_on": ["permanent"]}, {"max_retries": 99}, {"backoff_s": -1}):
        r = await env.api(
            "POST",
            "/agents",
            json={
                "name": "A",
                "role": "r",
                "goal": "g",
                "instructions": "i",
                "connection_id": conn["id"],
                "retry_policy": bad,
            },
        )
        assert r.status_code == 422, bad
    ok = await env.make_agent(
        name="A", connection_id=conn["id"], retry_policy={"max_retries": 1, "retry_on": ["provider"]}
    )
    assert ok["spec"]["retry_policy"] == {"max_retries": 1, "retry_on": ["provider"]}


def garbage(user: str, _s: str) -> str | None:
    first = user.splitlines()[0]
    if first == P.PLANNER:
        return plan(1, chain=False)
    if first == P.WORKER:
        return "I am sorry, no JSON here."  # a quality failure every time
    return None


async def starts_of(
    env: Env, team: dict[str, Any], *, coder_policy: dict[str, Any] | None, limits: dict[str, Any]
) -> int:
    if coder_policy is not None:
        coder = team["coders"][0]
        r = await env.api(
            "PUT", f"/agents/{coder['id']}", json={"spec": {**coder["spec"], "retry_policy": coder_policy}}
        )
        assert r.status_code == 200, r.text
    use_conn(env, garbage, delay_ms=5)
    m = await new_mission(env, team["team"]["id"], auto_approve_plan=True, limits={**limits, "max_replans": 0})
    d = await drive(env, m["id"], wait_s=60, until=("completed", "failed", "cancelled"))
    evs = await events(env, d["mission"]["run_id"])
    return sum(1 for e in evs if e["event_type"] == "task.started")


async def test_without_a_policy_the_missions_retries_apply(env: Env) -> None:
    t = await make_team(env, coders=1)
    assert await starts_of(env, t, coder_policy=None, limits={"max_retries": 2}) == 3


async def test_an_agent_can_ask_for_fewer_retries(env: Env) -> None:
    t = await make_team(env, coders=1)
    assert await starts_of(env, t, coder_policy={"max_retries": 0}, limits={"max_retries": 2}) == 1


async def test_an_agent_cannot_ask_for_more_retries_than_the_mission_allows(env: Env) -> None:
    t = await make_team(env, coders=1)
    assert await starts_of(env, t, coder_policy={"max_retries": 10}, limits={"max_retries": 1}) == 2


async def test_an_agent_retries_only_the_failure_kinds_it_listed(env: Env) -> None:
    t = await make_team(env, coders=1)
    # the failure here is a quality one; the agent only retries provider failures
    assert await starts_of(env, t, coder_policy={"retry_on": ["provider"]}, limits={"max_retries": 2}) == 1


async def test_the_agents_wait_is_used_but_never_beyond_the_cap(env: Env) -> None:
    t = await make_team(env, coders=1)
    coder = t["coders"][0]
    policy = {"backoff_s": 50, "max_retries": 1}  # asks for 50 s; the mission caps waits at 0.6 s
    assert (
        await env.api("PUT", f"/agents/{coder['id']}", json={"spec": {**coder["spec"], "retry_policy": policy}})
    ).status_code == 200
    conn = Down(lambda user, _s: plan(1, chain=False) if user.splitlines()[0] == P.PLANNER else None, 5)

    async def build(_s: Any, _r: Any) -> Down:
        return conn

    env.c.workforce.d.build_connection = build
    m = await new_mission(
        env,
        t["team"]["id"],
        auto_approve_plan=True,
        limits={"max_retries": 2, "retry_backoff_s": 0.1, "retry_backoff_max_s": 1, "max_replans": 0},
    )
    d = await drive(env, m["id"], wait_s=60, until=("completed", "failed", "cancelled"))
    starts = sorted(at(e) for e in await events(env, d["mission"]["run_id"]) if e["event_type"] == "task.started")
    assert len(starts) == 2  # its own max_retries of 1
    assert 0.9 <= starts[1] - starts[0] < 5  # waited up to the cap, not 50 s


async def test_an_agent_can_refuse_its_fallback_connection(env: Env) -> None:
    down = ConnectionFailure("bridge_unavailable", "The bridge is not running.")
    team, ids, conns = await mixed_team(env, fallback_for_a=["spare"], a_fail=down)
    agents = (await env.api("GET", "/agents")).json()["agents"]
    a = next(x for x in agents if x["name"] == "Coder A")
    assert (
        await env.api(
            "PUT", f"/agents/{a['id']}", json={"spec": {**a["spec"], "retry_policy": {"use_fallback": False}}}
        )
    ).status_code == 200
    m = await new_mission(env, team["id"], auto_approve_plan=True)
    d = await drive(env, m["id"], wait_s=90)
    assert not any(
        "Coder A" in c for c in conns[ids["spare"]].callers
    )  # the owner's list exists, but the agent opted out
    assert not [e for e in await events(env, d["mission"]["run_id"]) if e["event_type"] == "connection.fallback_used"]
