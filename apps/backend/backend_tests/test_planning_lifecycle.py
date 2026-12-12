"""Planning: independent work runs together, dependents wait, a blocked task is named, the objective is never lost."""

from __future__ import annotations

import json
from typing import Any

from app.workforce import prompts as P

from .conftest import Env
from .team_helpers import drive, events, make_team, new_mission
from .test_d_worker_session import Script, act, go
from .test_m3_verification import GOOD, Checker

OBJECTIVE = "Write an add function"


async def test_independent_tasks_overlap_and_dependents_wait(env: Env) -> None:
    team = await make_team(env, coders=2, delay=40)
    d = await drive(env, (await new_mission(env, team["team"]["id"], auto_approve_plan=True))["id"])
    assert d["mission"]["status"] == "completed"
    log = await events(env, d["mission"]["run_id"])

    def at(kind: str, task_id: str) -> int:
        return next(i for i, e in enumerate(log) if e["event_type"] == kind and e["payload"]["task_id"] == task_id)

    by_key = {t["key"]: t for t in d["tasks"]}
    first = [t for t in d["tasks"] if not t["depends_on"]]
    assert len(first) >= 2
    a, b = first[0]["id"], first[1]["id"]
    assert max(at("task.assigned", a), at("task.assigned", b)) < min(at("task.completed", a), at("task.completed", b))
    dependents = [t for t in d["tasks"] if t["depends_on"]]
    assert dependents
    for t in dependents:
        for need in t["depends_on"]:
            done = next(x["id"] for x in by_key.values() if need in (x["id"], x["key"]))
            assert at("task.completed", done) < at("task.assigned", t["id"])


def _task(key: str, *needs: str) -> dict[str, Any]:
    return {"id": key, "title": f"Do {key}", "description": "work", "role": "coder", "depends_on": list(needs)}


class Planned(Script):
    """Also answers the planner and the replanner itself, and keeps every prompt that carries the objective."""

    def __init__(self, steps: list[str], first: list[dict[str, Any]]) -> None:
        super().__init__(steps)
        self.first, self.replans, self.seen = first, 0, []

    def __call__(self, user: str, system: str) -> str | None:
        head = user.splitlines()[0]
        self.seen.append(user)
        if head == P.PLANNER:
            return json.dumps({"tasks": self.first})
        if head == P.REPLAN:
            self.replans += 1
            return json.dumps({"tasks": [_task(f"n{self.replans}")]})
        return super().__call__(user, system)


async def test_a_task_behind_a_failed_dependency_is_reported_blocked(env: Env) -> None:
    script = Planned([], [_task("t1"), _task("t2", "t1"), _task("t3", "t2")])  # nobody ever writes a file
    limits: Any = {"limits": {"worker_steps": 2, "max_retries": 0, "max_replans": 0}}
    d = await go(env, script, Checker(), limits=limits)
    assert d["mission"]["status"] == "failed"
    assert [t["status"] for t in d["tasks"] if t["depends_on"]] == ["pending", "pending"]
    assert "Blocked behind it: t2, t3." in d["mission"]["error"]["message"], d["mission"]["error"]


async def test_the_original_objective_survives_every_replan(env: Env) -> None:
    write = act("write", path="calc.py", content=GOOD)
    script = Planned(["FINAL: nothing", "FINAL: nothing", write, "FINAL: ok"], [_task("t1")])
    limits: Any = {"limits": {"worker_steps": 4, "max_retries": 0, "max_replans": 2}}
    d = await go(env, script, Checker(), limits=limits)
    assert d["mission"]["status"] == "completed" and script.replans == 2, d["mission"]
    working = [p for p in script.seen if p.splitlines()[0] in (P.REPLAN, P.WORKER, P.REVIEWER)]
    assert len(working) >= 6
    for prompt in working:
        label = "Owner's overall goal" if prompt.startswith(P.REVIEWER) else "Objective"
        assert f"{label}: {OBJECTIVE}" in prompt, prompt[:200]
    assert d["mission"]["objective"] == OBJECTIVE
