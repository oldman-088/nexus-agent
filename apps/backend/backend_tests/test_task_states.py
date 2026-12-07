"""Autonomous recovery: finer task states, failure classes and back-off (MOCK: scripted connections)."""

from __future__ import annotations

import asyncio
import datetime as dt
import time
from types import SimpleNamespace
from typing import Any

from app.connections.base import ConnectionFailure
from app.services.missions import task_state
from app.workforce import prompts as P
from app.workforce.task_runner import QUALITY_CODES, backoff_s, failure_class

from .conftest import Env
from .fakes_team import FuncConnection
from .team_helpers import detail, drive, events, make_team, new_mission
from .test_parallel_execution import plan, use_conn


def task(status: str = "pending", attempts: int = 0, error: Any = None) -> Any:
    return SimpleNamespace(status=status, attempts=attempts, error=error)


def test_task_state_rules() -> None:
    assert task_state(task(), []) == "ready"
    assert task_state(task(), ["completed", "completed"]) == "ready"
    assert task_state(task(), ["completed", "running"]) == "waiting_dependency"
    assert task_state(task(), ["pending"]) == "waiting_dependency"
    assert task_state(task(), ["completed", "failed"]) == "blocked"
    assert task_state(task(), ["cancelled"]) == "blocked"
    assert task_state(task(attempts=1, error={"code": "X"}), ["completed"]) == "retrying"
    for status in ("running", "completed", "failed", "cancelled", "replaced"):
        assert task_state(task(status), ["failed"]) == status  # a stored status other than pending is kept as it is


def test_failure_classes_decide_what_happens_next() -> None:
    assert failure_class("NO_WORKER", retry=False) == "permanent"
    assert failure_class("MERGE_DISABLED") == "permanent"
    assert all(failure_class(c) == "quality" for c in QUALITY_CODES)
    assert failure_class("TIMEOUT", from_connection=True) == "provider"
    assert failure_class("SOMETHING_ELSE") == "unknown"


def test_backoff_doubles_and_stops_at_the_cap() -> None:
    lim = {"retry_backoff_s": 2, "retry_backoff_max_s": 10}
    assert [backoff_s(lim, n) for n in (1, 2, 3, 4, 5)] == [2, 4, 8, 10, 10]


async def test_a_waiting_task_is_reported_as_waiting_for_its_dependencies_and_ready_when_they_finish(env: Env) -> None:
    t = await make_team(env, coders=2)
    use_conn(env, lambda user, _s: plan(2) if user.splitlines()[0] == P.PLANNER else None, delay_ms=150)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    seen: dict[str, set[str]] = {}
    deadline = time.monotonic() + 90
    d: dict[str, Any] = {}
    while time.monotonic() < deadline:
        d = await detail(env, m["id"])
        for x in d["tasks"]:
            seen.setdefault(x["key"], set()).add(x["state"])
        if d["mission"]["status"] in ("completed", "failed", "cancelled"):
            break
        if d["mission"]["status"] == "awaiting_plan_approval":
            await env.api("POST", f"/missions/{m['id']}/approve-plan")
        for a in (await env.api("GET", "/approvals")).json()["approvals"]:
            await env.api("POST", f"/approvals/{a['id']}/approve", json={})
        await asyncio.sleep(0.05)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert "waiting_dependency" in seen["z"], seen  # it really waited, and the API said so
    assert seen["p1"] & {"running"} and "ready" in seen["p1"] | seen["p2"]
    assert {x["state"] for x in d["tasks"]} == {"completed"}


def at(e: dict[str, Any]) -> float:
    return dt.datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")).timestamp()


class Down(FuncConnection):
    """Every worker call fails like a provider that is down (not uncertain, not retryable inside one call)."""

    def _reply(self, user: str, system: str) -> str:
        if user.splitlines()[0] == P.WORKER:
            raise ConnectionFailure("endpoint_unreachable", "The endpoint is not reachable.")
        return super()._reply(user, system)


async def test_a_provider_failure_is_retried_with_a_growing_wait_and_classified(env: Env) -> None:
    t = await make_team(env, coders=1, limits={"max_retries": 2, "retry_backoff_s": 0.4, "max_replans": 0})
    conn = Down(lambda user, _s: plan(1, chain=False) if user.splitlines()[0] == P.PLANNER else None, 5)

    async def build(_s: Any, _r: Any) -> Down:
        return conn

    env.c.workforce.d.build_connection = build
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"], wait_s=60, until=("completed", "failed", "cancelled"))
    evs = await events(env, d["mission"]["run_id"])
    starts = sorted(at(e) for e in evs if e["event_type"] == "task.started")
    failed = [e for e in evs if e["event_type"] == "task.failed"]
    assert len(starts) == 3 and len(failed) == 3  # 1 try + 2 retries, then it stops: no endless loop
    assert starts[1] - starts[0] >= 0.4 and starts[2] - starts[1] >= 0.8  # 0.4 s, then twice as long
    assert {e["payload"]["failure_class"] for e in failed} == {"provider"}
    assert [e["payload"]["will_retry"] for e in failed] == [True, True, False]
    assert d["mission"]["status"] in ("failed", "completed")


async def test_a_quality_failure_is_retried_at_once_not_after_a_wait(env: Env) -> None:
    t = await make_team(env, coders=1, limits={"max_retries": 1, "retry_backoff_s": 5, "max_replans": 0})

    def handler(user: str, _s: str) -> str | None:
        first = user.splitlines()[0]
        if first == P.PLANNER:
            return plan(1, chain=False)
        if first == P.WORKER:
            return "I am sorry, no JSON here."
        return None

    use_conn(env, handler, delay_ms=5)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"], wait_s=40, until=("completed", "failed", "cancelled"))
    evs = await events(env, d["mission"]["run_id"])
    starts = sorted(at(e) for e in evs if e["event_type"] == "task.started")
    failed = [e for e in evs if e["event_type"] == "task.failed"]
    assert len(starts) == 2 and {e["payload"]["failure_class"] for e in failed} == {"quality"}
    assert starts[1] - starts[0] < 4  # the 5 s back-off belongs to provider failures only


async def test_merging_switched_off_is_a_permanent_failure_that_is_not_retried(env: Env) -> None:
    assert (
        await env.api("PUT", "/approval-policies", json={"policies": {"merge_main": "disabled"}})
    ).status_code == 200
    t = await make_team(env, coders=1, limits={"max_retries": 3, "max_replans": 0})
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"], wait_s=40, approve_tools=False, until=("completed", "failed", "cancelled"))
    failed = [e for e in await events(env, d["mission"]["run_id"]) if e["event_type"] == "task.failed"]
    assert failed and {e["payload"]["code"] for e in failed} == {"MERGE_DISABLED"}
    assert {e["payload"]["failure_class"] for e in failed} == {"permanent"}
    assert not any(e["payload"]["will_retry"] for e in failed)  # trying again could not help
