from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from typing import Any

import pytest
from app.workforce import prompts as P

from .conftest import Env
from .fakes_team import FuncConnection
from .team_helpers import detail, drive, events, make_team, new_mission


def use_func(env: Env, handler: Callable[[str, str], str | None], delay: int = 0) -> FuncConnection:
    conn = FuncConnection(handler, delay)

    async def build(_s: Any, _row: Any) -> FuncConnection:
        return conn

    env.c.workforce.d.build_connection = build
    return conn


def kinds(evs: list[dict[str, Any]], *types: str) -> list[str]:
    return [e["event_type"] for e in evs if e["event_type"] in types]


async def wait_status(env: Env, mission_id: str, *statuses: str, wait_s: float = 30.0) -> dict[str, Any]:
    deadline = time.monotonic() + wait_s
    d: dict[str, Any] = {}
    while time.monotonic() < deadline:
        d = await detail(env, mission_id)
        if d["mission"]["status"] in statuses:
            return d
        await asyncio.sleep(0.05)
    raise AssertionError(f"mission never reached {statuses}; now {d['mission']['status']}")


# ----------------------------------------------------------------------------- the Definition of Done
async def test_full_mission_events_show_real_parallelism_and_approved_merges(env: Env) -> None:
    t = await make_team(env, coders=2, delay=25)
    m = await new_mission(env, t["team"]["id"])
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed"
    evs = await events(env, d["mission"]["run_id"])
    seq = {(e["event_type"], e["task_id"]): e["sequence"] for e in evs if e["task_id"]}
    keys = {x["key"]: x["id"] for x in d["tasks"]}
    # t1 and t2 are independent: both started before either finished (they really ran at the same time).
    first_done = min(seq[("task.completed", keys["t1"])], seq[("task.completed", keys["t2"])])
    assert seq[("task.started", keys["t1"])] < first_done and seq[("task.started", keys["t2"])] < first_done
    # t3 depends on both: it starts only after both finished.
    assert seq[("task.started", keys["t3"])] > max(
        seq[("task.completed", keys["t1"])], seq[("task.completed", keys["t2"])]
    )
    # Different workers took the parallel tasks.
    assigned = {e["task_id"]: e["agent_id"] for e in evs if e["event_type"] == "task.assigned"}
    assert assigned[keys["t1"]] != assigned[keys["t2"]]
    # Every merge was preceded by its own approval (protected branch).
    approvals = [e for e in evs if e["event_type"] == "approval.requested" and e["payload"]["tool"] == "merge_pr"]
    assert len(approvals) == 3
    for pr in d["pull_requests"]:
        req = next(e for e in approvals if e["payload"]["input"]["pr"] == pr["number"])
        merged = next(e for e in evs if e["event_type"] == "pr.merged" and e["payload"]["number"] == pr["number"])
        decided = next(
            e
            for e in evs
            if e["event_type"] == "approval.approved" and e["payload"]["approval_id"] == req["payload"]["approval_id"]
        )
        assert req["sequence"] < decided["sequence"] < merged["sequence"]
    assert kinds(evs, "plan.proposed", "plan.approved") == ["plan.proposed", "plan.approved"]
    assert [e["sequence"] for e in evs] == list(range(1, len(evs) + 1))


async def test_nothing_is_merged_without_the_owners_approval(env: Env) -> None:
    t = await make_team(env, coders=2)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    await asyncio.sleep(0.1)
    # The owner never approves anything: the PRs get opened and reviewed, then wait.
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        pending = (await env.api("GET", "/approvals")).json()["approvals"]
        if len([a for a in pending if a["tool"] == "merge_pr"]) == 2:
            break
        await asyncio.sleep(0.05)
    d = await detail(env, m["id"])
    assert d["mission"]["status"] == "running"
    assert sorted(p["status"] for p in d["pull_requests"]) == ["approved", "approved"] and not any(
        p["merge_commit"] for p in d["pull_requests"]
    )
    assert all(x["status"] != "completed" for x in d["tasks"])
    run_status = (await env.api("GET", f"/runs/{d['mission']['run_id']}")).json()["run"]["status"]
    assert run_status in ("running", "waiting_approval")
    await env.api("POST", f"/missions/{m['id']}/cancel")


async def test_sequential_pattern_runs_one_task_at_a_time(env: Env) -> None:
    t = await make_team(env, coders=2, pattern="sequential")
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    evs = await events(env, d["mission"]["run_id"])
    seq = {(e["event_type"], e["task_id"]): e["sequence"] for e in evs if e["task_id"]}
    k = {x["key"]: x["id"] for x in d["tasks"]}
    assert seq[("task.completed", k["t1"])] < seq[("task.started", k["t2"])]  # no overlap at all
    assert d["mission"]["status"] == "completed"


async def test_concurrency_limit_is_respected(env: Env) -> None:
    t = await make_team(env, coders=3, limits={"max_concurrency": 1})
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    evs = await events(env, d["mission"]["run_id"])
    started = [e["task_id"] for e in evs if e["event_type"] == "task.started"]
    done = {e["task_id"]: e["sequence"] for e in evs if e["event_type"] == "task.completed"}
    first = next(e for e in evs if e["event_type"] == "task.started")
    second = [e for e in evs if e["event_type"] == "task.started"][1]
    assert done[first["task_id"]] < second["sequence"] and len(started) == 3


# ----------------------------------------------------------------------------- planning
async def test_plan_must_be_approved_unless_auto_approve_is_on(env: Env) -> None:
    t = await make_team(env)
    m = await new_mission(env, t["team"]["id"])
    d = await wait_status(env, m["id"], "awaiting_plan_approval")
    assert [x["key"] for x in d["tasks"]] == ["t1", "t2", "t3"] and d["mission"]["plan_revision"] == 1
    await asyncio.sleep(0.3)
    d = await detail(env, m["id"])
    assert all(x["status"] == "pending" and x["attempts"] == 0 for x in d["tasks"])  # nothing runs before approval
    assert set(d["tasks"][2]["depends_on"]) == {d["tasks"][0]["id"], d["tasks"][1]["id"]}
    assert (await env.api("POST", f"/missions/{m['id']}/approve-plan")).status_code == 200
    assert (await env.api("POST", f"/missions/{m['id']}/approve-plan")).status_code == 409  # not waiting any more
    assert (await drive(env, m["id"]))["mission"]["status"] == "completed"


async def test_rejecting_a_plan_asks_the_planner_again_with_the_owners_reason(env: Env) -> None:
    t = await make_team(env)
    plans: list[str] = []

    def handler(user: str, _s: str) -> str | None:
        if user.startswith(P.PLANNER):
            plans.append(user)
        return None

    use_func(env, handler)
    m = await new_mission(env, t["team"]["id"])
    await wait_status(env, m["id"], "awaiting_plan_approval")
    assert (
        await env.api("POST", f"/missions/{m['id']}/reject-plan", json={"reason": "Use fewer tasks"})
    ).status_code == 200
    d = await wait_status(env, m["id"], "awaiting_plan_approval")
    assert d["mission"]["plan_revision"] == 2 and len(d["tasks"]) == 3  # the rejected tasks were discarded, not kept
    assert "Use fewer tasks" in plans[1] and "Clarifications:" in plans[1]
    evs = await events(env, d["mission"]["run_id"])
    assert kinds(evs, "plan.proposed", "plan.rejected") == ["plan.proposed", "plan.rejected", "plan.proposed"]


async def test_ambiguous_objective_triggers_a_clarification_question(env: Env) -> None:
    t = await make_team(env)
    m = await new_mission(env, t["team"]["id"], objective="Build something [ambiguous]", auto_approve_plan=True)
    d = await wait_status(env, m["id"], "awaiting_clarification")
    assert d["mission"]["clarification"] == "Which language should it be written in?" and d["tasks"] == []
    assert (await env.api("POST", f"/missions/{m['id']}/answer", json={"answer": ""})).status_code == 422
    assert (await env.api("POST", f"/missions/{m['id']}/answer", json={"answer": "Python"})).status_code == 200
    assert (await drive(env, m["id"]))["mission"]["status"] == "completed"


async def test_invalid_plans_are_retried_once_then_the_mission_fails_clearly(env: Env) -> None:
    t = await make_team(env)
    cyclic = json.dumps(
        {
            "tasks": [
                {"id": "a", "title": "A", "role": "coder", "depends_on": ["b"]},
                {"id": "b", "title": "B", "role": "coder", "depends_on": ["a"]},
            ]
        }
    )
    conn = use_func(env, lambda u, _s: cyclic if u.startswith(P.PLANNER) else None)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await wait_status(env, m["id"], "failed")
    assert d["mission"]["error"]["code"] == "PLAN_INVALID" and "cycle" in d["mission"]["error"]["message"]
    assert (
        len([p for p in conn.prompts if p.startswith(P.PLANNER)]) == 2 and "invalid" in conn.prompts[1]
    )  # one retry, told why
    assert d["tasks"] == []


async def test_planner_fixing_its_plan_on_the_second_try_is_accepted(env: Env) -> None:
    t = await make_team(env)
    good = json.dumps({"tasks": [{"id": "a", "title": "Only task", "role": "coder", "depends_on": []}]})
    calls = {"n": 0}

    def handler(u: str, _s: str) -> str | None:
        if u.startswith(P.PLANNER):
            calls["n"] += 1
            return "here is my plan: not json" if calls["n"] == 1 else good
        return None

    use_func(env, handler)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed" and [x["key"] for x in d["tasks"]] == ["a"]


async def test_missing_shared_contract_is_a_warning_the_owner_sees(env: Env) -> None:
    t = await make_team(env)
    plan = json.dumps(
        {
            "tasks": [
                {"id": "f", "title": "React screen", "role": "coder"},
                {"id": "b", "title": "REST endpoint", "role": "coder"},
            ]
        }
    )
    use_func(env, lambda u, _s: plan if u.startswith(P.PLANNER) else None)
    m = await new_mission(env, t["team"]["id"])
    d = await wait_status(env, m["id"], "awaiting_plan_approval")
    assert d["mission"]["plan_warnings"] == ["missing_shared_contract"]
    evs = await events(env, d["mission"]["run_id"])
    assert next(e for e in evs if e["event_type"] == "plan.proposed")["payload"]["warnings"] == [
        "missing_shared_contract"
    ]
    await env.api("POST", f"/missions/{m['id']}/cancel")


# ----------------------------------------------------------------------------- failures: retry, then replan
async def test_a_failing_task_is_retried_then_succeeds(env: Env) -> None:
    t = await make_team(env)
    m = await new_mission(env, t["team"]["id"], objective="Build it [fail-once]", auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed" and d["mission"]["replans"] == 0
    failed = next(x for x in d["tasks"] if "[fail-once]" in x["title"])
    assert failed["status"] == "completed" and failed["attempts"] == 2
    evs = await events(env, d["mission"]["run_id"])
    fails = [e for e in evs if e["event_type"] == "task.failed" and e["task_id"] == failed["id"]]
    assert (
        len(fails) == 1
        and fails[0]["payload"]["will_retry"] is True
        and fails[0]["payload"]["code"] == "BAD_WORKER_OUTPUT"
    )


async def test_retries_run_out_then_the_planner_replans_around_the_failed_task(env: Env) -> None:
    t = await make_team(env)
    m = await new_mission(env, t["team"]["id"], objective="Build it [fail-always]", auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed" and d["mission"]["replans"] == 1 and d["mission"]["plan_revision"] == 2
    by_key = {x["key"]: x for x in d["tasks"]}
    assert by_key["t2"]["status"] == "replaced" and by_key["t2"]["attempts"] == 3  # 1 try + 2 retries
    assert by_key["r1"]["status"] == "completed" and "(simplified)" in by_key["r1"]["title"]
    assert (
        by_key["t3"]["depends_on"]
        and by_key["r1"]["id"] in by_key["t3"]["depends_on"]
        and by_key["t2"]["id"] not in by_key["t3"]["depends_on"]
    )  # dependents now wait for the replacement
    evs = await events(env, d["mission"]["run_id"])
    fails = [
        e["payload"]["will_retry"]
        for e in evs
        if e["event_type"] == "task.failed" and e["task_id"] == by_key["t2"]["id"]
    ]
    assert fails == [True, True, False]
    assert kinds(evs, "plan.proposed") == ["plan.proposed", "plan.proposed"]
    assert (
        next(e for e in evs if e["event_type"] == "task.failed" and not e["payload"]["will_retry"])["sequence"]
        < [e for e in evs if e["event_type"] == "plan.proposed"][1]["sequence"]
    )


async def test_a_replan_needs_approval_too_unless_auto_approve_is_on(env: Env) -> None:
    t = await make_team(env)
    m = await new_mission(env, t["team"]["id"], objective="Build it [fail-always]")
    d = await drive(env, m["id"], until=("completed", "failed"), decide=None, approve_plan=False) if False else None
    del d
    await wait_status(env, m["id"], "awaiting_plan_approval")
    await env.api("POST", f"/missions/{m['id']}/approve-plan")
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        for a in (await env.api("GET", "/approvals")).json()["approvals"]:
            await env.api("POST", f"/approvals/{a['id']}/approve", json={})
        d2 = await detail(env, m["id"])
        if d2["mission"]["status"] == "awaiting_plan_approval" and d2["mission"]["plan_revision"] == 2:
            break
        await asyncio.sleep(0.05)
    assert d2["mission"]["plan_revision"] == 2 and d2["mission"]["status"] == "awaiting_plan_approval"
    assert next(x for x in d2["tasks"] if x["key"] == "r1")["status"] == "pending"
    assert (await drive(env, m["id"]))["mission"]["status"] == "completed"


async def test_replan_limit_makes_the_mission_fail_with_the_reason(env: Env) -> None:
    t = await make_team(env, limits={"max_replans": 0})
    m = await new_mission(env, t["team"]["id"], objective="Build it [fail-always]", auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "failed" and d["mission"]["error"]["code"] == "TASK_FAILED"
    assert any(x["status"] == "failed" for x in d["tasks"])
    # The owner can retry the failed task by hand; the mission continues.
    failed = next(x for x in d["tasks"] if x["status"] == "failed")
    use_func(
        env,
        lambda u, _s: (
            json.dumps({"summary": "fixed", "files": [{"path": "fixed.py", "content": "x = 1\n"}]})
            if u.startswith(P.WORKER) and "Task title: Write the tests [fail-always]" in u
            else None
        ),
    )
    assert (await env.api("POST", f"/missions/{m['id']}/tasks/{failed['id']}/retry")).status_code == 200
    final = await drive(env, m["id"])
    assert final["mission"]["status"] == "completed", (
        final["mission"]["error"],
        [(x["key"], x["status"], x["error"]) for x in final["tasks"]],
    )


# ----------------------------------------------------------------------------- review
async def test_unparsable_reviewer_answer_is_retried_with_a_strict_json_prompt(env: Env) -> None:
    t = await make_team(env)
    conn = use_func(env, lambda u, _s: None)
    m = await new_mission(env, t["team"]["id"], objective="Build it [bad-verdict]", auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed"
    # by the pull request's own title: the goal, which every reviewer is now told, carries the marker too
    reviews = [p for p in conn.prompts if p.startswith(P.REVIEWER) and "[bad-verdict]" in P.field(p, "Pull request #3")]
    assert len(reviews) == 2 and P.STRICT_JSON not in reviews[0] and P.STRICT_JSON in reviews[1]
    pr = (await env.api("GET", f"/pull-requests/{d['pull_requests'][2]['id']}")).json()
    assert [r["verdict"] for r in pr["reviews"]] == ["approve"]


async def test_reviewer_that_never_returns_json_escalates_to_the_owner(env: Env) -> None:
    t = await make_team(env, coders=1)
    use_func(env, lambda u, _s: "I like it." if u.startswith(P.REVIEWER) else None)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    deadline = time.monotonic() + 30
    esc = None
    while time.monotonic() < deadline and esc is None:
        esc = next(
            (a for a in (await env.api("GET", "/approvals")).json()["approvals"] if a["tool"] == "review_verdict"), None
        )
        await asyncio.sleep(0.05)
    assert esc is not None and "could not be understood" in esc["input"]["question"]
    d = await detail(env, m["id"])
    assert all(p["status"] != "merged" for p in d["pull_requests"])  # never a silent default
    assert (await env.api("POST", f"/approvals/{esc['id']}/approve", json={"reason": "looks fine"})).status_code == 200
    final = await drive(env, m["id"])
    assert final["mission"]["status"] == "completed"
    review = (await env.api("GET", f"/pull-requests/{final['pull_requests'][0]['id']}")).json()["reviews"][0]
    assert review["verdict"] == "escalated"


async def test_requested_changes_send_the_task_back_with_the_feedback(env: Env) -> None:
    t = await make_team(env)
    conn = use_func(env, lambda u, _s: None)
    m = await new_mission(env, t["team"]["id"], objective="Build it [request-changes]", auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed"
    t1 = next(x for x in d["tasks"] if x["key"] == "t1")
    assert t1["attempts"] == 2 and t1["status"] == "completed"
    prs = [p for p in d["pull_requests"] if p["task_id"] == t1["id"]]
    assert [p["status"] for p in prs] == ["changes_requested", "merged"]
    assert any("Review feedback: Please handle the edge case." in p for p in conn.prompts if p.startswith(P.WORKER))
    first = (await env.api("GET", f"/pull-requests/{prs[0]['id']}")).json()
    assert first["reviews"][0]["verdict"] == "request_changes" and first["reviews"][0]["comments"] == [
        "Please handle the edge case."
    ]


# ----------------------------------------------------------------------------- merge approval and conflicts
async def test_rejected_merge_closes_the_pr_and_leaves_main_untouched(env: Env) -> None:
    t = await make_team(env, coders=1, limits={"max_replans": 0})
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"], decide=lambda a: False)
    assert d["mission"]["status"] == "failed"
    assert not any(p["status"] == "merged" for p in d["pull_requests"])
    assert any(p["status"] == "closed" for p in d["pull_requests"])
    failed = next(x for x in d["tasks"] if x["status"] == "failed")
    assert failed["error"]["code"] == "MERGE_REJECTED" and failed["attempts"] == 1  # a refusal is not retried


async def test_conflicting_changes_are_detected_and_redone_on_top_of_main(env: Env) -> None:
    # A conflict needs both workers to start from the same main: a slow model keeps them overlapping under load.
    t = await make_team(env, coders=2, delay=250)
    m = await new_mission(env, t["team"]["id"], objective="Build it [conflict]", auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed"
    evs = await events(env, d["mission"]["run_id"])
    conflicts = [e for e in evs if e["event_type"] == "task.failed" and e["payload"]["code"] == "MERGE_CONFLICT"]
    assert len(conflicts) == 1 and conflicts[0]["payload"]["will_retry"] is True
    assert sorted(p["status"] for p in d["pull_requests"]).count("merged") == 3


async def test_unsafe_file_paths_from_a_worker_never_touch_the_repository(env: Env) -> None:
    t = await make_team(env, coders=1, limits={"max_retries": 0, "max_replans": 0})
    evil = json.dumps({"summary": "x", "files": [{"path": "../../etc/evil", "content": "pwned"}]})
    use_func(env, lambda u, _s: evil if u.startswith(P.WORKER) else None)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "failed"
    assert (
        all(x["error"]["code"] == "BAD_WORKER_OUTPUT" for x in d["tasks"] if x["status"] == "failed")
        and d["pull_requests"] == []
    )


# ----------------------------------------------------------------------------- owner controls
async def test_pause_resume_and_cancel(env: Env) -> None:
    t = await make_team(env, coders=2, delay=40)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    await wait_status(env, m["id"], "running")
    assert (await env.api("POST", f"/missions/{m['id']}/pause")).json()["status"] == "paused"
    assert (await env.api("POST", f"/missions/{m['id']}/pause")).status_code == 409
    await asyncio.sleep(0.5)
    before = await detail(env, m["id"])
    await asyncio.sleep(0.5)
    after = await detail(env, m["id"])
    assert [x["status"] for x in before["tasks"]] == [
        x["status"] for x in after["tasks"]
    ]  # paused: no new work is started
    assert (await env.api("POST", f"/missions/{m['id']}/resume")).json()["status"] == "running"
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed"
    assert (await env.api("POST", f"/missions/{m['id']}/cancel")).status_code == 409


async def test_cancel_stops_running_work_and_closes_open_prs(env: Env) -> None:
    t = await make_team(env, coders=2, delay=30)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if any(a["tool"] == "merge_pr" for a in (await env.api("GET", "/approvals")).json()["approvals"]):
            break
        await asyncio.sleep(0.05)
    r = await env.api("POST", f"/missions/{m['id']}/cancel")
    assert r.status_code == 200
    d = await wait_status(env, m["id"], "cancelled")
    assert all(x["status"] in ("cancelled", "completed") for x in d["tasks"]) and not any(
        p["status"] in ("open", "approved") for p in d["pull_requests"]
    )
    assert "run.cancelled" in kinds(await events(env, d["mission"]["run_id"]), "run.cancelled")
    assert (await env.api("GET", "/approvals")).json()["approvals"] == []  # waiting approvals no longer need a decision
    assert (await env.api("GET", f"/runs/{d['mission']['run_id']}")).json()["run"]["status"] == "cancelled"


async def test_reassign_a_waiting_task_to_a_chosen_worker(env: Env) -> None:
    t = await make_team(env, coders=2, limits={"max_concurrency": 1})
    m = await new_mission(env, t["team"]["id"])
    d = await wait_status(env, m["id"], "awaiting_plan_approval")
    t3 = next(x for x in d["tasks"] if x["key"] == "t3")
    coder_b = t["coders"][1]["id"]
    assert (
        await env.api("POST", f"/missions/{m['id']}/tasks/{t3['id']}/reassign", json={"agent_id": coder_b})
    ).status_code == 200
    bad = await env.api(
        "POST", f"/missions/{m['id']}/tasks/{t3['id']}/reassign", json={"agent_id": t["reviewer"]["id"]}
    )
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "not_a_worker"
    final = await drive(env, m["id"])
    assigned = {
        e["task_id"]: e["agent_id"]
        for e in await events(env, final["mission"]["run_id"])
        if e["event_type"] == "task.assigned"
    }
    assert assigned[t3["id"]] == coder_b


async def test_selector_pattern_lets_the_manager_choose_the_worker(env: Env) -> None:
    t = await make_team(env, coders=2, pattern="selector", limits={"max_concurrency": 1})
    chosen = t["coders"][1]["id"]
    use_func(env, lambda u, _s: json.dumps({"agent_id": chosen}) if u.startswith(P.SELECTOR) else None)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    agents = {e["agent_id"] for e in await events(env, d["mission"]["run_id"]) if e["event_type"] == "task.assigned"}
    assert agents == {chosen}


# ----------------------------------------------------------------------------- emergency stop and per-agent stop
async def test_emergency_stop_halts_everything_and_blocks_new_work(env: Env) -> None:
    t = await make_team(env, coders=2, delay=40)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    await wait_status(env, m["id"], "running")
    await asyncio.sleep(0.2)
    r = await env.api("POST", "/system/emergency-stop", json={"engaged": True, "reason": "test"})
    assert r.status_code == 200 and r.json() == {"engaged": True}
    d = await wait_status(env, m["id"], "paused")
    assert d["mission"]["pause_reason"] == "emergency_stop"
    assert all(x["status"] in ("pending", "completed") for x in d["tasks"])  # running tasks went back to the pool
    assert (
        await env.api("POST", "/missions", json={"team_id": t["team"]["id"], "title": "x", "objective": "y"})
    ).status_code == 423
    assert (await env.api("POST", f"/missions/{m['id']}/resume")).status_code == 423
    conn_id = t["connection"]["id"]
    agent = await env.make_agent(name="Chatty", connection_id=conn_id)
    conv = (await env.api("POST", "/conversations", json={"agent_id": agent["id"]})).json()
    blocked = await env.api("POST", f"/conversations/{conv['id']}/messages", json={"text": "hi"})
    assert blocked.status_code == 423 and blocked.json()["detail"]["code"] == "emergency_stop_engaged"
    evs = await events(env, d["mission"]["run_id"])
    assert "run.paused" in kinds(evs, "run.paused")
    assert (await env.api("GET", "/audit")).json()["entries"][0]["action"] in (
        "emergency_stop.engage",
        "agent.create",
        "mission.create",
    )
    # Clearing it does not restart anything by itself; the owner resumes.
    assert (await env.api("POST", "/system/emergency-stop", json={"engaged": False})).json() == {"engaged": False}
    assert (await env.api("GET", f"/missions/{m['id']}")).json()["mission"]["status"] == "paused"
    assert (await env.api("POST", f"/missions/{m['id']}/resume")).status_code == 200
    assert (await drive(env, m["id"]))["mission"]["status"] == "completed"


async def test_emergency_stop_also_cancels_a_running_chat(env: Env) -> None:
    t = await make_team(env, coders=1)
    hold = asyncio.Event()
    conn = use_func(env, lambda u, _s: None)
    del conn
    agent = await env.make_agent(name="Slow", connection_id=t["connection"]["id"])
    from .fakes import ScriptedConnection

    fake = ScriptedConnection(["FINAL: long"], hold=hold)
    env.use(fake)
    conv = (await env.api("POST", "/conversations", json={"agent_id": agent["id"]})).json()
    run_id = (await env.api("POST", f"/conversations/{conv['id']}/messages", json={"text": "hi"})).json()["run"]["id"]
    await env.wait_run(run_id, "running")
    await asyncio.sleep(0.2)
    await env.api("POST", "/system/emergency-stop", json={"engaged": True})
    assert (await env.wait_run(run_id, "cancelled"))["status"] == "cancelled" and fake.cancelled
    await env.api("POST", "/system/emergency-stop", json={"engaged": False})


async def test_per_agent_stop_moves_the_task_to_another_worker(env: Env) -> None:
    t = await make_team(env, coders=2, delay=50)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    coder_a = t["coders"][0]["id"]
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        d = await detail(env, m["id"])
        if any(x["assigned_agent_id"] == coder_a and x["status"] == "running" for x in d["tasks"]):
            break
        await asyncio.sleep(0.02)
    r = await env.api("POST", f"/agents/{coder_a}/stop")
    assert r.status_code == 200 and r.json()["tasks"] == 1
    final = await drive(env, m["id"])
    assert final["mission"]["status"] == "completed"
    evs = await events(env, final["mission"]["run_id"])
    stopped = [e for e in evs if e["event_type"] == "task.failed" and e["payload"]["code"] == "AGENT_STOP"]
    assert len(stopped) == 1 and stopped[0]["payload"]["will_retry"] is True and stopped[0]["agent_id"] == coder_a
    redone = next(
        e
        for e in evs
        if e["event_type"] == "task.assigned"
        and e["task_id"] == stopped[0]["task_id"]
        and e["sequence"] > stopped[0]["sequence"]
    )
    assert redone["agent_id"] != coder_a  # the stopped agent does not get that task back
    assert (
        next(x for x in final["tasks"] if x["id"] == stopped[0]["task_id"])["attempts"] == 1
    )  # a stop does not use up the retry budget


async def test_cancel_works_even_when_no_task_is_running_for_example_during_planning(env: Env) -> None:
    t = await make_team(env, coders=2, delay=150)  # the planner's answer takes a few seconds to stream
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    await asyncio.sleep(0.3)
    assert (await detail(env, m["id"]))["mission"]["status"] == "planning"
    assert (await env.api("POST", f"/missions/{m['id']}/cancel")).status_code == 200
    d = await wait_status(env, m["id"], "cancelled", wait_s=10)
    assert d["tasks"] == [] and not env.c.workforce.is_live(m["id"])  # the engine really stopped
    assert (await env.api("GET", f"/runs/{d['mission']['run_id']}")).json()["run"]["status"] == "cancelled"


async def test_cancel_after_a_pause_and_resume_between_tasks(env: Env) -> None:
    t = await make_team(env, coders=1, delay=40)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    await wait_status(env, m["id"], "running")
    await env.api("POST", f"/missions/{m['id']}/pause")
    await asyncio.sleep(0.3)
    await env.api("POST", f"/missions/{m['id']}/resume")
    await asyncio.sleep(0.1)
    assert (await env.api("POST", f"/missions/{m['id']}/cancel")).status_code == 200
    await wait_status(env, m["id"], "cancelled", wait_s=10)
    assert not env.c.workforce.is_live(m["id"])


async def test_cancel_drops_a_resume_that_arrived_while_the_paused_engine_was_still_stopping(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = env.c.workforce
    stopping = asyncio.Event()

    async def held(*_: Any) -> None:  # the paused engine stays on its way out until it is cancelled
        stopping.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(engine, "_save_active", held)
    t = await make_team(env, coders=1, delay=40)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    await wait_status(env, m["id"], "running")
    await env.api("POST", f"/missions/{m['id']}/pause")
    await asyncio.wait_for(stopping.wait(), 10)
    await env.api("POST", f"/missions/{m['id']}/resume")
    assert (await env.api("POST", f"/missions/{m['id']}/cancel")).status_code == 200
    assert not engine.is_live(m["id"])  # the remembered resume must not start the engine again
    assert (await detail(env, m["id"]))["mission"]["status"] == "cancelled"


@pytest.mark.parametrize("started", [True, False])
async def test_cancel_before_the_engine_has_loaded_the_mission(
    env: Env, monkeypatch: pytest.MonkeyPatch, started: bool
) -> None:
    engine = env.c.workforce
    loading = asyncio.Event()
    load = engine._load
    calls = 0

    async def slow_first_load(mission_id: str) -> Any:
        nonlocal calls
        calls += 1
        if calls == 1 and started:
            loading.set()
            await asyncio.Event().wait()
        return await load(mission_id)

    t = await make_team(env, coders=1)
    with monkeypatch.context() as patched:  # create the mission without an engine, then start one by hand
        patched.setattr(engine, "kick", lambda _id: None)
        m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    monkeypatch.setattr(engine, "_load", slow_first_load)
    engine.kick(m["id"])
    if started:
        await asyncio.wait_for(loading.wait(), 10)
    await engine.cancel(m["id"])  # not started: the engine task has not run a single step
    assert not engine.is_live(m["id"])
    assert (await detail(env, m["id"]))["mission"]["status"] == "cancelled"


@pytest.mark.parametrize(("wanted", "together"), [(1, 1), (None, 2), (50, 2)])
async def test_the_manager_chooses_how_many_run_in_parallel(env: Env, wanted: int | None, together: int) -> None:
    def planner(prompt: str, _system: str) -> str | None:
        if not prompt.startswith(P.PLANNER + "\n"):
            return None
        tasks = [{"id": f"t{i}", "title": f"Write part {i}", "role": "coder", "depends_on": []} for i in (1, 2)]
        return json.dumps({"tasks": tasks} if wanted is None else {"parallel": wanted, "tasks": tasks})

    use_func(env, planner, delay=15)
    team = await make_team(env, coders=2)
    mission = await new_mission(env, team["team"]["id"])
    done = await drive(env, mission["id"])
    assert done["mission"]["status"] == "completed", done["mission"]["error"]
    running = peak = 0
    for e in await events(env, mission["run_id"]):
        if e["event_type"] == "task.started":
            running += 1
            peak = max(peak, running)
        elif e["event_type"] in ("task.completed", "task.failed"):
            running -= 1
    assert peak == together
