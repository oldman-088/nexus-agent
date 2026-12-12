"""The limits of a worker's working session, and permissions that are read when the action is taken."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from app.core import agent_permissions
from app.runtimes import policy
from app.workforce import task_runner
from app.workforce.context import DEFAULT_LIMITS

from .conftest import Env
from .team_helpers import drive, events, make_team, new_mission
from .test_d_worker_session import STEPS, Script, act, go
from .test_m3_verification import GOOD, UNITTEST, Checker

WRITE = act("write", path="calc.py", content=GOOD)


def test_the_policy_stops_on_each_limit_and_only_then() -> None:
    limits = policy.Limits(3, max_tool_calls=2, timeout_s=10, max_tokens=100)
    assert limits.stop(steps=2, active_s=10, tokens=99) is None
    assert limits.stop(steps=3) == "STEP_LIMIT"
    assert limits.stop(active_s=10.1) == "RUN_TIMEOUT"
    assert limits.stop(tokens=100) == "TOKEN_LIMIT"
    key = policy.call_key("read", {"path": "a"})
    assert limits.refuse_call(calls=1, recent=[key], key=key) is None
    assert limits.refuse_call(calls=1, recent=[key, key], key=key) == "LOOP_DETECTED"
    assert limits.refuse_call(calls=2, recent=[], key=key) == "TOOL_LIMIT"


def _failures(d: Any) -> set[str]:
    return {t["error"]["code"] for t in d["tasks"] if t["error"]}


async def test_a_session_that_runs_out_of_time_is_not_accepted(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.workforce import session

    real, ticks = session.time.monotonic, [0.0]

    class Clock:
        @staticmethod
        def monotonic() -> float:
            ticks[0] += 100  # every look at the clock is 100 seconds later
            return real() + ticks[0]

    monkeypatch.setattr(session, "time", Clock)
    d = await go(
        env,
        Script([WRITE] + [act("list")] * 2 + [WRITE] * 20),
        Checker(),
        limits={"limits": {"worker_steps": 12, "session_timeout_s": 150}},
    )
    assert d["mission"]["status"] != "completed" and d["pull_requests"] == []
    assert _failures(d) == {"SESSION_INCOMPLETE"}
    assert "150 seconds" in d["tasks"][0]["error"]["message"]


async def test_a_session_stops_at_its_token_budget(env: Env) -> None:
    script = Script([WRITE] + [act("list")] * 2 + [WRITE] * 20)
    d = await go(env, script, Checker(), limits={"limits": {"worker_steps": 12, "session_tokens": 10}})
    assert d["mission"]["status"] != "completed" and d["pull_requests"] == []
    assert _failures(d) == {"SESSION_INCOMPLETE"}
    assert "10 tokens" in d["tasks"][0]["error"]["message"]


async def test_a_worker_repeating_the_same_call_is_stopped(env: Env) -> None:
    script = Script([act("read", path="README.md")] * 40)
    d = await go(env, script, Checker())
    assert d["mission"]["status"] != "completed" and _failures(d) == {"LOOP_DETECTED"}
    assert "You already made this exact call" in script.prompts[2]


async def test_running_a_check_again_after_a_change_is_not_a_loop(env: Env) -> None:
    run = act("run", commands=[UNITTEST])
    script = Script(
        [act("write", path="calc.py", content=GOOD + f"# {i}\n") if i % 2 == 0 else run for i in range(8)]
        + ["FINAL: ok"]
    )
    d = await go(env, script, Checker())
    assert d["mission"]["status"] == "completed", d["tasks"]


async def test_a_permission_revoked_mid_session_stops_the_next_call(env: Env) -> None:
    script = Script([])

    class Revoking(Checker):
        async def run(self, *a: Any, **kw: Any) -> Any:
            results = await super().run(*a, **kw)
            for agent in (await env.api("GET", "/agents")).json()["agents"]:
                spec = (await env.api("GET", f"/agents/{agent['id']}")).json()["spec"]
                denied = {**spec, "permissions": {"deny": ["task.execute"]}}
                assert (await env.api("PUT", f"/agents/{agent['id']}", json={"spec": denied})).status_code == 200
            return results

    script.steps = [act("run", commands=[UNITTEST]), WRITE, "FINAL: ok"]
    d = await go(env, script, Revoking(), limits=STEPS)
    failed = [e for e in await events(env, d["mission"]["run_id"]) if e["event_type"] == "tool.execution.failed"]
    assert any("not permitted to task.execute" in e["payload"]["message"] for e in failed)
    assert d["mission"]["status"] != "completed" and d["pull_requests"] == []


def test_worker_steps_are_zero_by_default() -> None:
    assert DEFAULT_LIMITS["worker_steps"] == 0


def test_the_narrowest_setting_wins() -> None:
    both = agent_permissions.narrowest(
        {"deny": ["pr.open"], "max_tool_risk": "high"}, {"allow": ["task.execute"], "max_tool_risk": "low"}
    )
    assert both == {"deny": ["pr.open"], "allow": ["task.execute"], "max_tool_risk": "low"}


async def test_a_slow_permission_check_does_not_give_one_worker_all_the_tasks(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Choosing a worker and counting the task against it must not be separated by a wait."""
    real = task_runner.require_permission

    async def slow(deps: Any, ctx: Any, member: Any, permission: str, **kw: Any) -> None:
        if permission == "task.delegate":
            await asyncio.sleep(0.3)
        await real(deps, ctx, member, permission, **kw)

    monkeypatch.setattr(task_runner, "require_permission", slow)
    team = await make_team(env, coders=2)
    d = await drive(env, (await new_mission(env, team["team"]["id"], auto_approve_plan=True))["id"])
    assert d["mission"]["status"] == "completed"
    first = [t for t in d["tasks"] if not t["depends_on"]]
    assert len(first) >= 2 and len({t["assigned_agent_id"] for t in first}) == 2, first


async def test_nothing_is_assigned_after_a_pause_was_answered(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """The pause arrives while a task is about to be given out."""
    real, reached = task_runner.require_permission, asyncio.Event()

    async def slow(deps: Any, ctx: Any, member: Any, permission: str, **kw: Any) -> None:
        if permission == "task.delegate":
            reached.set()
            await asyncio.sleep(0.5)
        await real(deps, ctx, member, permission, **kw)

    monkeypatch.setattr(task_runner, "require_permission", slow)
    team = await make_team(env, coders=2)
    m = await new_mission(env, team["team"]["id"], auto_approve_plan=True)
    await asyncio.wait_for(reached.wait(), 30)
    assert (await env.api("POST", f"/missions/{m['id']}/pause")).status_code == 200
    await asyncio.sleep(1.5)
    run_id = (await env.api("GET", f"/missions/{m['id']}")).json()["mission"]["run_id"]
    assert [e for e in await events(env, run_id) if e["event_type"] == "task.assigned"] == []
    monkeypatch.setattr(task_runner, "require_permission", real)
    assert (await env.api("POST", f"/missions/{m['id']}/resume")).status_code == 200
    assert (await drive(env, m["id"]))["mission"]["status"] == "completed"
