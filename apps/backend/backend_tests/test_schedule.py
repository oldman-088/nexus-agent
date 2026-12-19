"""What the owner sees before approving: the rounds, the mode, the safe number of profiles."""

from __future__ import annotations

from app.core import capacity
from app.workforce import schedule

from .conftest import Env
from .team_helpers import detail, drive, make_team, new_mission
from .test_missions import use_func

SAFE = {"profile_mb": 800, "safe": 2}


def test_rounds_put_independent_tasks_together_and_dependents_after() -> None:
    deps = {"c": ["a", "b"]}
    assert schedule.rounds(["a", "b", "c"], deps, 4) == [["a", "b"], ["c"]]
    assert schedule.rounds(["a", "b", "c"], deps, 1) == [["a"], ["b"], ["c"]]


def test_preview_warns_above_the_safe_value_and_in_sequential_mode_runs_one() -> None:
    tasks = [("a", "A"), ("b", "B"), ("c", "C")]
    p = schedule.preview(tasks, {}, sequential=False, max_concurrency=4, workers=4, safe=SAFE)
    assert p["concurrency"] == 4
    assert "concurrency_above_safe" in p["warnings"] and len(p["rounds"][0]["together"]) >= 2
    s = schedule.preview(tasks, {}, sequential=True, max_concurrency=4, workers=4, safe=SAFE)
    assert s["mode"] == "sequential" and s["concurrency"] == 1 and len(s["rounds"]) == 3 and s["warnings"] == []


def test_safe_concurrency_is_measured_and_at_least_one() -> None:
    assert capacity.safe_concurrency(profile_mb=10**9)["safe"] == 1
    assert capacity.measure_profile_mb(default=777) > 0


async def test_a_mission_can_be_sequential_and_shows_its_schedule(env: Env) -> None:
    use_func(env, lambda _u, _s: None)
    t = await make_team(env, coders=2)
    m = await new_mission(env, t["team"]["id"], mode="sequential")
    assert m["limits"]["sequential"] == 1
    d = await drive(env, m["id"], until=("awaiting_plan_approval", "completed"), approve_plan=False)
    sched = (await detail(env, m["id"]))["schedule"]
    assert d["mission"]["status"] in ("awaiting_plan_approval", "completed")
    assert sched["mode"] == "sequential" and sched["concurrency"] == 1


async def test_fifty_workers_is_the_ceiling(env: Env) -> None:
    t = await make_team(env, coders=1)
    ok = await env.api(
        "POST",
        "/missions",
        json={"team_id": t["team"]["id"], "title": "x", "objective": "y", "limits": {"max_workers": 50}},
    )
    bad = await env.api(
        "POST",
        "/missions",
        json={"team_id": t["team"]["id"], "title": "x", "objective": "y", "limits": {"max_workers": 51}},
    )
    assert ok.status_code == 201 and bad.status_code == 422


def test_contracts_reach_only_the_tasks_that_need_them() -> None:
    import json

    import pytest
    from app.workforce import plan, prompts

    reply = json.dumps(
        {
            "contracts": [{"id": "c1", "text": "api.total(items: list[int]) -> int"}],
            "tasks": [
                {
                    "id": "t1",
                    "title": "Api",
                    "description": "d",
                    "role": "coder",
                    "owns": ["a.py"],
                    "contracts": ["c1"],
                },
                {"id": "t2", "title": "Ui", "description": "d", "role": "coder", "owns": ["b.py"]},
            ],
        }
    )
    _q, tasks, _w = plan.parse_planner_reply(reply, {"coder"})
    assert tasks[0].contracts == ["api.total(items: list[int]) -> int"] and tasks[1].contracts == []
    assert "api.total(items" in prompts.worker_prompt("o", "t1", "T", "d", 1, [], None, contracts=tasks[0].contracts)
    assert "Contracts you must follow" not in prompts.worker_prompt("o", "t2", "T", "d", 1, [], None)
    bad = reply.replace('"contracts": ["c1"]', '"contracts": ["zz"]')
    with pytest.raises(plan.PlanError):
        plan.parse_planner_reply(bad, {"coder"})


async def test_the_capacity_route_suggests_a_safe_value(env: Env) -> None:
    r = await env.api("GET", "/team-capacity")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["max_workers"] == 50 and body["safe"] >= 1 and body["profile_mb"] > 0
