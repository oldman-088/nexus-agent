"""Phase 4: team leaders (MOCK: scripted models play the manager, the leader and the workers)."""

from __future__ import annotations

from typing import Any

from app.workforce import prompts as P

from .conftest import Env
from .team_helpers import detail, drive, events, make_team, new_mission
from .test_formation import analysis, make_org, scripted, use_func
from .test_parallel_execution import plan, planner, use_conn

DIRECTIVE = "LEADER-DIRECTIVE: keep it small and tested."


async def led_team(env: Env, coders: int = 2) -> dict[str, Any]:
    """A team of manager + reviewer + workers + ONE leader (a second team made from the same agents)."""
    t = await make_team(env, coders=coders)
    leader = await env.make_agent(
        name="Squad Lead", connection_id=t["connection"]["id"], role="Team leader", specialization="Delivery lead"
    )
    members = [
        {"agent_id": t["manager"]["id"], "role": "manager", "capabilities": ["planning"]},
        {"agent_id": leader["id"], "role": "leader", "capabilities": ["coordination"]},
        *[{"agent_id": c["id"], "role": "coder", "capabilities": ["python"]} for c in t["coders"]],
        {"agent_id": t["reviewer"]["id"], "role": "reviewer", "capabilities": []},
    ]
    r = await env.api(
        "POST", "/teams", json={"name": "Led team", "pattern": "hierarchical", "limits": {}, "members": members}
    )
    assert r.status_code == 201, r.text
    return {**t, "team": r.json(), "leader": leader}


def leader_script(seen: dict[str, list[str]], base: Any = None, fail: tuple[str, ...] = ()) -> Any:
    def handler(user: str, system: str) -> str | None:
        first = user.splitlines()[0]
        if first == P.LEAD_BRIEF:
            seen.setdefault("brief", []).append(user)
            return DIRECTIVE
        if first == P.LEAD_SUPPORT:
            seen.setdefault("support", []).append(user)
            return "SUPPORT: the failing part needs a different approach; please re-plan it."
        if first == P.SQUAD_REPORT:
            seen.setdefault("report", []).append(user)
            return "SQUAD-REPORT: all parts delivered by my team."
        if first == P.WORKER:
            seen.setdefault("worker", []).append(user)
            if any(f"Task title: {t}" in user for t in fail):
                return "I am sorry, I could not complete this task."
        if first == P.AGGREGATOR:
            seen.setdefault("aggregator", []).append(user)
        if first == P.REPLAN:
            seen.setdefault("replan", []).append(user)
        return base(user, system) if base else None

    return handler


async def test_a_team_has_at_most_one_leader_and_a_leader_never_gets_tasks(env: Env) -> None:
    t = await led_team(env, coders=1)
    other = await env.make_agent(name="Second", connection_id=t["connection"]["id"], role="x")
    members = [*(await env.api("GET", f"/teams/{t['team']['id']}")).json()["members"]]
    body = {
        "name": "Led team",
        "pattern": "hierarchical",
        "limits": {},
        "members": [{"agent_id": m["agent_id"], "role": m["role"], "capabilities": m["capabilities"]} for m in members]
        + [{"agent_id": other["id"], "role": "leader", "capabilities": []}],
    }
    r = await env.api("PUT", f"/teams/{t['team']['id']}", json=body)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "multiple_leaders"


async def test_the_leader_briefs_each_worker_and_reports_once_to_the_general_manager(env: Env) -> None:
    t = await led_team(env, coders=3)
    seen: dict[str, list[str]] = {}
    use_conn(env, leader_script(seen, planner(plan(3))), delay_ms=5)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"], wait_s=120)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    leader_id, manager_id = t["leader"]["id"], t["manager"]["id"]
    # every task (3 parts + the final one) was briefed by the leader, and the worker saw that directive
    assert len(seen["brief"]) == 4
    assert len(seen["worker"]) == 4 and all(DIRECTIVE in w for w in seen["worker"])
    evs = await events(env, d["mission"]["run_id"])
    handed = [e for e in evs if e["event_type"] == "agent.delegated" and e["payload"]["from_agent_id"] == leader_id]
    assert len(handed) == 4
    # the manager still hands the work to the squad (the leader's own work is only directing)
    assert all(t_["assigned_agent_id"] != leader_id for t_ in d["tasks"])
    # ONE consolidated report from the leader, and the manager's summary is built from it
    reports = [e for e in evs if e["event_type"] == "squad.report"]
    assert len(reports) == 1 and reports[0]["payload"]["completed"] == 4 and reports[0]["payload"]["failed"] == 0
    assert len(seen["report"]) == 1
    assert "Team report from Squad Lead: SQUAD-REPORT" in seen["aggregator"][0]
    msgs = (await env.api("GET", f"/messages?mission_id={m['id']}&limit=300")).json()["messages"]
    mine = [x for x in msgs if x["sender_agent_id"] == leader_id and x["recipient_agent_id"] == manager_id]
    assert len(mine) == 1 and mine[0]["content"].startswith("REPORT: SQUAD-REPORT")
    assert (await detail(env, m["id"]))["mission"]["squad_reports"][leader_id].startswith("SQUAD-REPORT")


async def test_a_team_without_a_leader_works_exactly_as_before(env: Env) -> None:
    t = await make_team(env, coders=2)
    seen: dict[str, list[str]] = {}
    use_conn(env, leader_script(seen, planner(plan(2))), delay_ms=5)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"], wait_s=120)
    assert d["mission"]["status"] == "completed"
    assert "brief" not in seen and "report" not in seen and all("leader's directive" not in w for w in seen["worker"])
    assert not [e for e in await events(env, d["mission"]["run_id"]) if e["event_type"] == "squad.report"]


async def test_a_silent_leader_does_not_block_the_work(env: Env) -> None:
    t = await led_team(env, coders=1)
    seen: dict[str, list[str]] = {}

    def handler(user: str, system: str) -> str | None:
        if user.splitlines()[0] in (P.LEAD_BRIEF, P.SQUAD_REPORT):
            return ""  # the leader says nothing useful
        return leader_script(seen, planner(plan(1, chain=False)))(user, system)

    use_conn(env, handler, delay_ms=5)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"], wait_s=120)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert all("leader's directive" not in w for w in seen["worker"])
    evs = await events(env, d["mission"]["run_id"])
    # no usable report text: an honest plain tally is reported instead
    rep = next(e for e in evs if e["event_type"] == "squad.report")
    assert "completed" in rep["payload"]["report"]


async def test_a_task_that_failed_for_good_is_escalated_by_the_leader_with_a_diagnosis(env: Env) -> None:
    t = await led_team(env, coders=2)
    seen: dict[str, list[str]] = {}
    use_conn(env, leader_script(seen, planner(plan(2, chain=False)), fail=("Independent part 2",)), delay_ms=5)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True, limits={"max_retries": 0})
    d = await drive(env, m["id"], wait_s=120, until=("completed", "failed", "cancelled"))
    evs = await events(env, d["mission"]["run_id"])
    asked = [e for e in evs if e["event_type"] == "team.support_requested"]
    # one request per task that failed for good (the replacement task failed too, for the same scripted reason)
    by_key = {x["id"]: x["key"] for x in d["tasks"]}
    assert [by_key[e["task_id"]] for e in asked] == ["p2", "r1"]
    assert (
        asked[0]["payload"]["from_agent_id"] == t["leader"]["id"]
        and asked[0]["payload"]["to_agent_id"] == t["manager"]["id"]
    )
    assert "different approach" in asked[0]["payload"]["reason"]
    # the general manager decides with the leader's diagnosis in front of it
    assert seen.get("replan") and "SUPPORT: the failing part needs a different approach" in seen["replan"][0]
    msgs = (await env.api("GET", f"/messages?mission_id={m['id']}&limit=300")).json()["messages"]
    assert any(x["content"].startswith("SUPPORT NEEDED") and x["sender_agent_id"] == t["leader"]["id"] for x in msgs)


async def test_the_manager_forms_squads_around_the_leaders_of_the_teams_it_draws_from(env: Env) -> None:
    org = await make_org(env)
    leader = await env.make_agent(
        name="Backend Lead", connection_id=org["connection"]["id"], role="Backend lead", specialization="Backend"
    )
    team = (await env.api("GET", f"/teams/{org['team']['id']}")).json()
    members = [
        {"agent_id": m["agent_id"], "role": m["role"], "capabilities": m["capabilities"]} for m in team["members"]
    ]
    members.append({"agent_id": leader["id"], "role": "leader", "capabilities": ["coordination"]})
    r = await env.api(
        "PUT",
        f"/teams/{org['team']['id']}",
        json={"name": "All hands", "pattern": "hierarchical", "limits": {}, "members": members},
    )
    assert r.status_code == 200, r.text
    seen: dict[str, list[str]] = {}
    use_func(env, leader_script(seen, scripted(analysis("simple", ("backend", ["python"], 1)))))
    m = await new_mission(
        env, org["team"]["id"], objective="Add a health endpoint", auto_approve_plan=True, formation="auto"
    )
    d = await drive(env, m["id"], wait_s=150)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    formed = d["mission"]["formed"]
    assert [s["leader_agent_id"] for s in formed["squads"]] == [leader["id"]]
    assert formed["squads"][0]["workers"] == [w["agent_id"] for w in formed["workers"]]
    temp = (await env.api("GET", f"/teams/{d['mission']['team_id']}")).json()["members"]
    assert [x["role"] for x in temp].count("leader") == 1
    assert leader["id"] not in [w["agent_id"] for w in formed["workers"]]  # a leader is never chosen as a worker
    assert seen["brief"] and seen["report"]


async def test_the_squads_view_shows_leader_members_directives_support_and_the_report(env: Env) -> None:
    t = await led_team(env, coders=2)
    spec = {**t["coders"][0]["spec"], "specialization": "Python services", "skills": ["fastapi"]}
    assert (await env.api("PUT", f"/agents/{t['coders'][0]['id']}", json={"spec": spec})).status_code == 200
    seen: dict[str, list[str]] = {}
    use_conn(env, leader_script(seen, planner(plan(2, chain=False)), fail=("Independent part 2",)), delay_ms=5)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True, limits={"max_retries": 0, "max_replans": 0})
    await drive(env, m["id"], wait_s=120, until=("completed", "failed", "cancelled"))
    squads = (await env.api("GET", f"/missions/{m['id']}/squads")).json()["squads"]
    assert len(squads) == 1
    sq = squads[0]
    assert sq["leader"]["agent_id"] == t["leader"]["id"] and sq["leader"]["name"] == "Squad Lead"
    assert {x["agent_id"] for x in sq["members"]} == {c["id"] for c in t["coders"]}
    coder_a = next(x for x in sq["members"] if x["agent_id"] == t["coders"][0]["id"])
    assert coder_a["specialization"] == "Python services" and coder_a["skills"] == ["fastapi"]
    assert {task["key"] for x in sq["members"] for task in x["tasks"]} >= {"p1", "p2"}
    assert {d["text"] for d in sq["directives"]} == {DIRECTIVE} and {d["task_key"] for d in sq["directives"]} >= {
        "p1",
        "p2",
    }
    assert (
        next(r["task_key"] for r in sq["support_requests"]) == "p2"
        and "different approach" in sq["support_requests"][0]["text"]
    )
    assert any(s["task_key"] == "p2" and s["status"] == "failed" for s in sq["stuck"])


async def test_a_team_without_a_leader_has_no_squads(env: Env) -> None:
    t = await make_team(env, coders=1)
    m = await new_mission(env, t["team"]["id"])
    assert (await env.api("GET", f"/missions/{m['id']}/squads")).json()["squads"] == []
    await env.api("POST", f"/missions/{m['id']}/cancel")
