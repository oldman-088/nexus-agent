"""Phase 4: is the parallelism real? MOCK tests with measurable timing.

The workers are scripted demo models with a fixed delay per model call, so every task takes a known amount of time. The
checks use the recorded event timestamps (millisecond clock times) of ``task.started`` / ``task.completed``, not
event order alone, and not any progress number.

This is the mock provider only. It says nothing about real Browser Bridge workers (those need Tampermonkey in every
worker profile).
"""

from __future__ import annotations

import datetime as dt
import itertools
import json
from collections.abc import Callable
from typing import Any

from app.workforce import prompts as P

from .conftest import Env
from .fakes_team import FuncConnection
from .team_helpers import detail, drive, events, make_team, new_mission

DELAY_MS = 250  # one model call; a task is a worker call plus a reviewer call


def at(e: dict[str, Any]) -> float:
    return dt.datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")).timestamp()


def use_conn(env: Env, handler: Callable[[str, str], str | None], delay_ms: int = DELAY_MS) -> FuncConnection:
    conn = FuncConnection(handler, delay_ms)

    async def build(_s: Any, _row: Any) -> FuncConnection:
        return conn

    env.c.workforce.d.build_connection = build
    return conn


def plan(independent: int = 4, *, chain: bool = True) -> str:
    tasks = [
        {"id": f"p{i}", "title": f"Independent part {i}", "description": f"part {i}", "role": "coder", "depends_on": []}
        for i in range(1, independent + 1)
    ]
    if chain:
        tasks.append(
            {
                "id": "z",
                "title": "Final step",
                "description": "needs every part",
                "role": "coder",
                "depends_on": [t["id"] for t in tasks],
            }
        )
    return json.dumps({"tasks": tasks})


def planner(reply: str, fail: tuple[str, ...] = ()) -> Callable[[str, str], str | None]:
    def handler(user: str, _system: str) -> str | None:
        first = user.splitlines()[0]
        if first == P.PLANNER:
            return reply
        if first == P.WORKER and any(f"Task title: {t}" in user for t in fail):
            return "I am sorry, I could not complete this task."
        return None

    return handler


class Timeline:
    """Start/finish time and worker of every task, from the recorded events."""

    def __init__(self, d: dict[str, Any], evs: list[dict[str, Any]]) -> None:
        self.key = {t["id"]: t["key"] for t in d["tasks"]}
        self.starts: dict[str, list[float]] = {}
        self.ends: dict[str, list[float]] = {}
        self.workers: dict[str, set[str]] = {}
        self.depends = {t["key"]: [x for x in t["depends_on"]] for t in d["tasks"]}
        for e in evs:
            k = self.key.get(e.get("task_id") or "")
            if not k:
                continue
            if e["event_type"] == "task.started":
                self.starts.setdefault(k, []).append(at(e))
            elif e["event_type"] == "task.completed":
                self.ends.setdefault(k, []).append(at(e))
            elif e["event_type"] == "task.assigned":
                self.workers.setdefault(k, set()).add(e["agent_id"])

    def first_start(self, k: str) -> float:
        return min(self.starts[k])

    def done(self, k: str) -> float:
        return max(self.ends[k])

    def max_overlap(self, keys: list[str]) -> int:
        """The most tasks of ``keys`` that were running at the same moment (first start .. completion)."""
        points = [(self.first_start(k), 1) for k in keys if k in self.ends] + [
            (self.done(k), -1) for k in keys if k in self.ends
        ]
        running = best = 0
        for _t, delta in sorted(points, key=lambda p: (p[0], p[1])):  # an end at the same instant frees its slot first
            running += delta
            best = max(best, running)
        return best


async def run(
    env: Env, *, coders: int, reply: str, fail: tuple[str, ...] = (), limits: dict[str, int] | None = None
) -> tuple[dict[str, Any], Timeline, list[dict[str, Any]]]:
    t = await make_team(env, coders=coders, limits=limits)
    use_conn(env, planner(reply, fail))
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"], wait_s=120)
    evs = await events(env, d["mission"]["run_id"])
    return d, Timeline(d, evs), evs


async def test_four_independent_tasks_really_overlap_and_the_dependent_one_waits(env: Env) -> None:
    d, tl, _ = await run(env, coders=4, reply=plan(4))
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    parts = ["p1", "p2", "p3", "p4"]
    # every independent task started before ANY of them finished: they genuinely ran at the same time
    assert max(tl.first_start(k) for k in parts) < min(tl.done(k) for k in parts)
    assert tl.max_overlap(parts) == 4
    # the same wall-clock facts, as a duration: four tasks took far less than four tasks one after another
    span = max(tl.done(k) for k in parts) - min(tl.first_start(k) for k in parts)
    one_task = min(tl.done(k) - tl.first_start(k) for k in parts)
    assert span < 2.5 * one_task, (span, one_task)
    # the dependent task starts only after all four have completed
    assert tl.first_start("z") >= max(tl.done(k) for k in parts)
    # four different workers took the four parallel tasks
    assert len({next(iter(tl.workers[k])) for k in parts}) == 4


async def test_a_task_is_never_running_twice_at_once(env: Env) -> None:
    d, tl, _ = await run(env, coders=4, reply=plan(4))
    assert d["mission"]["status"] == "completed"
    for k, starts in tl.starts.items():
        assert len(starts) == 1, f"{k} was started {len(starts)} times"
    assert all(len(v) == 1 for v in tl.ends.values())
    # each worker handled one task at a time
    by_worker: dict[str, list[tuple[float, float]]] = {}
    for k in tl.starts:
        w = next(iter(tl.workers[k]))
        by_worker.setdefault(w, []).append((tl.first_start(k), tl.done(k)))
    for spans in by_worker.values():
        spans.sort()
        assert all(a[1] <= b[0] for a, b in itertools.pairwise(spans)), spans


async def test_max_concurrency_is_respected(env: Env) -> None:
    d, tl, _ = await run(env, coders=4, reply=plan(4), limits={"max_concurrency": 2})
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    parts = ["p1", "p2", "p3", "p4"]
    assert tl.max_overlap(parts) == 2  # two at a time: never more, and really two (not serial)


async def test_a_failing_task_does_not_stop_the_unrelated_ones(env: Env) -> None:
    t = await make_team(env, coders=4)
    use_conn(env, planner(plan(4, chain=False), fail=("Independent part 2",)))
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"], wait_s=120, until=("completed", "failed", "cancelled"))
    states = {x["key"]: x["status"] for x in d["tasks"]}
    assert states["p1"] == states["p3"] == states["p4"] == "completed", states
    assert states["p2"] in ("failed", "replaced")  # it failed on its own; the others carried on
    evs = await events(env, d["mission"]["run_id"])
    tl = Timeline(d, evs)
    # the others did not wait for the failing one to give up
    assert max(tl.done(k) for k in ("p1", "p3", "p4")) <= max(tl.starts["p2"]) + 30


async def test_the_manager_hears_about_every_completed_task(env: Env) -> None:
    d, _, evs = await run(env, coders=4, reply=plan(4))
    assert d["mission"]["status"] == "completed"
    manager = next(e["payload"]["from_agent_id"] for e in evs if e["event_type"] == "agent.delegated")
    msgs = (await env.api("GET", f"/messages?mission_id={d['mission']['id']}&limit=300")).json()["messages"]
    done = [m for m in msgs if m["recipient_agent_id"] == manager and m["content"].count("DONE") >= 1]
    assert len(done) == 5  # one completion report per task (4 parallel + the final one)
    completed = [e for e in evs if e["event_type"] == "task.completed"]
    assert len(completed) == 5


async def test_serial_pattern_does_not_overlap_so_the_overlap_check_can_fail(env: Env) -> None:
    """Control: the sequential pattern must show NO overlap, proving the check measures something."""
    t = await make_team(env, coders=4, pattern="sequential")
    use_conn(env, planner(plan(4)))
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"], wait_s=180)
    tl = Timeline(d, await events(env, d["mission"]["run_id"]))
    assert d["mission"]["status"] == "completed"
    assert tl.max_overlap(["p1", "p2", "p3", "p4"]) == 1
    assert (await detail(env, m["id"]))["mission"]["status"] == "completed"
