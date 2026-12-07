"""Phase 1: dynamic team formation.

MOCK tests only: a scripted demo model plays every agent; nothing talks to a real provider.

The scripted manager answers the analysis prompt with whatever the test says; the code under test (matching registered
roles/capabilities, building the temporary team, assigning, recruiting) is real.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from app.workforce import formation as F
from app.workforce import prompts as P
from app.workforce.plan import PlanError

from .conftest import Env
from .fakes_team import FuncConnection
from .team_helpers import detail, drive, events, new_mission


def use_func(env: Env, handler: Callable[[str, str], str | None]) -> FuncConnection:
    conn = FuncConnection(handler, 0)

    async def build(_s: Any, _row: Any) -> FuncConnection:
        return conn

    env.c.workforce.d.build_connection = build
    return conn


def analysis(complexity: str, *needs: tuple[str, list[str], int]) -> str:
    return json.dumps(
        {
            "complexity": complexity,
            "needs": [{"role": r, "skills": s, "workers": n, "reason": "test"} for r, s, n in needs],
        }
    )


def roster_roles(prompt: str) -> list[str]:
    """The roles in the planner prompt's team roster, in order, without repeats."""
    block = prompt.split("Team (role: capabilities):\n", 1)[1].split("\nWorkers available", 1)[0]
    return list(dict.fromkeys(re.findall(r"^- ([a-z0-9_-]+):", block, re.M)))


def scripted(
    reply_analysis: str, *, fail_workers: tuple[str, ...] = (), final_task: bool = False
) -> Callable[[str, str], str | None]:
    """Manager: answers the analysis, plans one independent task per roster role (+ a final one depending on all)."""

    def handler(user: str, system: str) -> str | None:
        first = user.splitlines()[0]
        if first == P.FORMATION:
            return reply_analysis
        if first == P.PLANNER:
            roles = roster_roles(user)
            tasks = [
                {
                    "id": f"t{i + 1}",
                    "title": f"Do the {r} part",
                    "description": f"{r} work",
                    "role": r,
                    "depends_on": [],
                }
                for i, r in enumerate(roles)
            ]
            if final_task:
                tasks.append(
                    {
                        "id": "final",
                        "title": "Integrate everything",
                        "description": "put it together",
                        "role": roles[0],
                        "depends_on": [t["id"] for t in tasks],
                    }
                )
            return json.dumps({"tasks": tasks})
        if first == P.WORKER and any(f"You are {n}." in system for n in fail_workers):
            return "I am sorry, I could not complete this task."
        return None

    return handler


async def make_org(env: Env) -> dict[str, Any]:
    """One permanent team "All hands" with a manager, a reviewer and workers of different registered specializations."""
    conn = (
        await env.api(
            "POST", "/connections", json={"kind": "custom", "name": "Demo", "config": {"engine": "demo", "delay_ms": 0}}
        )
    ).json()

    async def agent(name: str, **kw: Any) -> dict[str, Any]:
        return await env.make_agent(name=name, connection_id=conn["id"], role=name, **kw)

    a = {
        "boss": await agent("Boss"),
        "rev": await agent("Reviewer"),
        "dev_a": await agent("Dev A", tools=["file_write"]),
        "dev_b": await agent("Dev B"),
        "ui": await agent("UI Dev"),
        "res": await agent("Researcher"),
        "writer": await agent("Writer"),
    }
    members = [
        {"agent_id": a["boss"]["id"], "role": "manager", "capabilities": ["planning"]},
        {"agent_id": a["dev_a"]["id"], "role": "backend", "capabilities": ["python", "fastapi"]},
        {"agent_id": a["dev_b"]["id"], "role": "backend", "capabilities": ["python"]},
        {"agent_id": a["ui"]["id"], "role": "frontend", "capabilities": ["react", "css"]},
        {"agent_id": a["res"]["id"], "role": "researcher", "capabilities": ["research", "sources"]},
        {"agent_id": a["writer"]["id"], "role": "writer", "capabilities": ["docs"]},
        {"agent_id": a["rev"]["id"], "role": "reviewer", "capabilities": []},
    ]
    r = await env.api(
        "POST", "/teams", json={"name": "All hands", "pattern": "hierarchical", "limits": {}, "members": members}
    )
    assert r.status_code == 201, r.text
    return {"team": r.json(), "agents": a, "connection": conn}


def worker_ids(formed: dict[str, Any]) -> list[str]:
    return [w["agent_id"] for w in formed["workers"]]


async def run_auto(env: Env, org: dict[str, Any], reply: str, objective: str, **kw: Any) -> dict[str, Any]:
    use_func(env, scripted(reply, **kw))
    m = await new_mission(env, org["team"]["id"], objective=objective, auto_approve_plan=True, formation="auto")
    return await drive(env, m["id"], wait_s=150)


async def members_of(env: Env, team_id: str) -> list[dict[str, Any]]:
    return (await env.api("GET", f"/teams/{team_id}")).json()["members"]  # type: ignore[no-any-return]


# ------------------------------------------------------------------------------------------ pure matching
def cand(name: str, roles: set[str], caps: set[str], tools: set[str] | None = None, **kw: Any) -> F.Candidate:
    return F.Candidate(name, name, roles=roles, capabilities=caps, tools=tools or set(), **kw)


def test_matching_uses_only_registered_data() -> None:
    pool = [cand("a", {"backend"}, {"python"}), cand("b", {"writer"}, {"docs"}, role_text="great at security audits")]
    # role_text alone never qualifies: "security" is only free text on b.
    sel = F.select_workers(F.Analysis("simple", [F.Need("security", [], 1)]), pool, max_workers=5)
    assert sel.picks == [] and sel.missing == [{"role": "security", "reason": "no_registered_agent"}]
    # a registered capability qualifies even when the role name differs
    sel = F.select_workers(F.Analysis("simple", [F.Need("docs", [], 1)]), pool, max_workers=5)
    assert [p.agent_id for p in sel.picks] == ["b"] and sel.picks[0].role == "writer"


def test_size_cap_and_max_workers_limit_the_team() -> None:
    pool = [cand(f"d{i}", {"backend"}, {"python"}) for i in range(6)]
    need = F.Need("backend", [], 5)
    assert len(F.select_workers(F.Analysis("simple", [need]), pool, max_workers=9).picks) == 1
    assert len(F.select_workers(F.Analysis("moderate", [need]), pool, max_workers=9).picks) == 3
    assert len(F.select_workers(F.Analysis("complex", [need]), pool, max_workers=2).picks) == 2


def test_unavailable_agents_are_never_picked_and_the_least_busy_wins() -> None:
    pool = [
        cand("off", {"backend"}, {"python"}, available=False),
        cand("busy", {"backend"}, {"python"}, busy=3),
        cand("free", {"backend"}, {"python"}, busy=0),
    ]
    sel = F.select_workers(F.Analysis("moderate", [F.Need("backend", [], 2)]), pool, max_workers=5)
    assert [p.agent_id for p in sel.picks] == ["free", "busy"]


def test_analysis_must_be_valid() -> None:
    assert F.parse_analysis(analysis("simple", ("backend", ["python"], 1)), 5).needs[0].skills == ["python"]
    for bad in ("not json", "{}", analysis("huge", ("a", [], 1)), json.dumps({"complexity": "simple", "needs": []})):
        try:
            F.parse_analysis(bad, 5)
        except PlanError:
            continue
        raise AssertionError(f"accepted {bad!r}")


# ------------------------------------------------------------------------------------------ whole missions
async def test_simple_mission_uses_one_suitable_worker_and_a_temporary_team(env: Env) -> None:
    org = await make_org(env)
    d = await run_auto(env, org, analysis("simple", ("backend", ["python"], 3)), "Write a small python function")
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    formed = d["mission"]["formed"]
    assert formed["complexity"] == "simple" and len(formed["workers"]) == 1
    assert formed["workers"][0]["role"] == "backend" and formed["workers"][0]["name"] in ("Dev A", "Dev B")
    # the unnecessary specialists were never activated
    ag = org["agents"]
    idle = {ag["ui"]["id"], ag["res"]["id"], ag["writer"]["id"]}
    assigned = {t["assigned_agent_id"] for t in d["tasks"]}
    assert not (assigned & idle) and not any(w in idle for w in worker_ids(formed))


async def test_programming_research_and_mixed_missions_pick_the_right_specialists(env: Env) -> None:
    org = await make_org(env)
    ag = org["agents"]
    code = await run_auto(env, org, analysis("simple", ("backend", ["fastapi"], 1)), "Build an API endpoint")
    assert worker_ids(code["mission"]["formed"]) == [ag["dev_a"]["id"]]  # registered fastapi: only Dev A has it
    research = await run_auto(
        env, org, analysis("simple", ("researcher", ["sources"], 1)), "Find sources about solar power"
    )
    assert worker_ids(research["mission"]["formed"]) == [ag["res"]["id"]]
    mixed = await run_auto(
        env,
        org,
        analysis("moderate", ("backend", ["python"], 1), ("frontend", ["react"], 1), ("researcher", ["research"], 1)),
        "Build a dashboard with an API and add a literature review",
    )
    assert mixed["mission"]["status"] == "completed", mixed["mission"]["error"]
    names = {w["role"] for w in mixed["mission"]["formed"]["workers"]}
    assert names == {"backend", "frontend", "researcher"}  # the writer was not needed
    assert ag["writer"]["id"] not in worker_ids(mixed["mission"]["formed"])


async def test_temporary_team_belongs_to_its_mission_and_permanent_teams_are_untouched(env: Env) -> None:
    org = await make_org(env)
    before = await members_of(env, org["team"]["id"])
    d = await run_auto(env, org, analysis("moderate", ("backend", [], 2)), "Two backend jobs")
    mission = d["mission"]
    temp_id = mission["formed"]["team_id"]
    assert mission["team_id"] == temp_id != org["team"]["id"]
    temp = (await env.api("GET", f"/teams/{temp_id}")).json()
    assert temp["kind"] == "temporary" and temp["mission_id"] == mission["id"]
    roles = sorted(m["role"] for m in temp["members"])
    assert roles == ["backend", "backend", "manager", "reviewer"]
    # the permanent team is exactly as it was, and listings hide the temporary one unless asked
    assert await members_of(env, org["team"]["id"]) == before
    assert (await env.api("GET", f"/teams/{org['team']['id']}")).json()["kind"] == "permanent"
    listed = (await env.api("GET", "/teams")).json()["teams"]
    assert [t["id"] for t in listed] == [org["team"]["id"]]
    every = (await env.api("GET", "/teams?include_temporary=true")).json()["teams"]
    assert {t["id"] for t in every} == {org["team"]["id"], temp_id}
    # a temporary team cannot be edited by hand
    r = await env.api(
        "PUT", f"/teams/{temp_id}", json={"name": "x", "pattern": "hierarchical", "limits": {}, "members": []}
    )
    assert r.status_code == 409 and r.json()["detail"]["code"] == "team_is_temporary"
    # the mission history stays readable, and the formation was announced as an event
    evs = await events(env, mission["run_id"])
    formed_evt = next(e for e in evs if e["event_type"] == "team.formed")
    assert formed_evt["payload"]["team_id"] == temp_id and len(formed_evt["payload"]["workers"]) == 2


async def test_fixed_formation_is_the_old_behaviour(env: Env) -> None:
    org = await make_org(env)
    use_func(env, scripted("unused"))
    m = await new_mission(env, org["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["team_id"] == org["team"]["id"] and d["mission"]["formed"] is None


async def test_missing_specialization_is_reported_and_the_rest_still_works(env: Env) -> None:
    org = await make_org(env)
    conn = use_func(env, scripted(analysis("moderate", ("backend", ["python"], 1), ("cybersecurity", ["pentest"], 1))))
    m = await new_mission(
        env, org["team"]["id"], objective="Build it and pentest it", auto_approve_plan=True, formation="auto"
    )
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    formed = d["mission"]["formed"]
    assert formed["missing"] == [{"role": "cybersecurity", "reason": "no_registered_agent"}]
    assert {w["role"] for w in formed["workers"]} == {"backend"}
    planner = next(p for p in conn.prompts if p.startswith(P.PLANNER))
    assert "No registered worker has these specializations: cybersecurity" in planner


async def test_no_suitable_worker_fails_clearly_instead_of_guessing(env: Env) -> None:
    org = await make_org(env)
    d = await run_auto(env, org, analysis("simple", ("cybersecurity", ["pentest"], 1)), "Pentest the site")
    assert d["mission"]["status"] == "failed"
    err = d["mission"]["error"]
    assert err["code"] == "FORMATION_NO_WORKERS" and "cybersecurity" in err["message"]
    assert d["tasks"] == []  # nothing was planned or run with the wrong people


async def test_disabled_workers_are_replaced_by_an_available_one(env: Env) -> None:
    org = await make_org(env)
    ag = org["agents"]
    r = await env.api("POST", f"/agents/{ag['dev_a']['id']}/enabled", json={"enabled": False})
    assert r.status_code == 200, r.text
    d = await run_auto(env, org, analysis("simple", ("backend", ["python"], 1)), "A python job")
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert worker_ids(d["mission"]["formed"]) == [ag["dev_b"]["id"]]


async def test_unreadable_analysis_falls_back_visibly_to_the_whole_team(env: Env) -> None:
    org = await make_org(env)
    d = await run_auto(env, org, "I think it is a nice project!", "Anything")
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    formed = d["mission"]["formed"]
    assert formed["fallback"].startswith("analysis_failed") and d["mission"]["team_id"] == org["team"]["id"]
    evs = await events(env, d["mission"]["run_id"])
    assert next(e for e in evs if e["event_type"] == "team.formed")["payload"]["fallback"]


async def test_dependent_task_waits_for_the_parallel_ones(env: Env) -> None:
    org = await make_org(env)
    d = await run_auto(
        env,
        org,
        analysis("moderate", ("backend", [], 1), ("frontend", [], 1), ("researcher", [], 1)),
        "Three parts then integrate",
        final_task=True,
    )
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    evs = await events(env, d["mission"]["run_id"])
    keys = {t["key"]: t["id"] for t in d["tasks"]}
    seq = {(e["event_type"], e["task_id"]): e["sequence"] for e in evs if e["task_id"]}
    last_part = max(seq[("task.completed", keys[k])] for k in keys if k != "final")
    assert seq[("task.started", keys["final"])] > last_part
    assignee = {e["task_id"]: e["agent_id"] for e in evs if e["event_type"] == "task.assigned"}
    team_agents = {m["agent_id"] for m in await members_of(env, d["mission"]["team_id"])}
    assert set(assignee.values()) <= team_agents  # nobody outside the formed team did any work


async def test_failed_worker_is_replaced_by_a_recruited_one_and_the_mission_completes(env: Env) -> None:
    org = await make_org(env)
    ag = org["agents"]
    # Dev A (the best registered match: it has more capabilities) always fails; the team starts with only Dev A.
    use_func(env, scripted(analysis("simple", ("backend", ["fastapi"], 1)), fail_workers=("Dev A",)))
    m = await new_mission(env, org["team"]["id"], objective="One backend job", auto_approve_plan=True, formation="auto")
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed", (
        d["mission"]["error"],
        [(t["key"], t["status"], t["error"]) for t in d["tasks"]],
    )
    assert worker_ids(d["mission"]["formed"]) == [ag["dev_a"]["id"]]
    evs = await events(env, d["mission"]["run_id"])
    recruited = [e for e in evs if e["event_type"] == "team.worker_recruited"]
    assert len(recruited) == 1 and recruited[0]["payload"]["agent_id"] in (ag["dev_b"]["id"],)
    assigned = [e["agent_id"] for e in evs if e["event_type"] == "task.assigned"]
    assert (
        assigned[0] == ag["dev_a"]["id"] and assigned[-1] == ag["dev_b"]["id"]
    )  # moved to somebody else after the failure
    members = await members_of(env, d["mission"]["team_id"])
    assert ag["dev_b"]["id"] in {x["agent_id"] for x in members}
    # the permanent team still has exactly its seven members
    assert len(await members_of(env, org["team"]["id"])) == 7


async def test_failed_worker_moves_to_a_teammate_without_recruiting(env: Env) -> None:
    org = await make_org(env)
    ag = org["agents"]
    use_func(env, scripted(analysis("moderate", ("backend", [], 2)), fail_workers=("Dev A",)))
    m = await new_mission(env, org["team"]["id"], objective="Backend", auto_approve_plan=True, formation="auto")
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    evs = await events(env, d["mission"]["run_id"])
    assert not [e for e in evs if e["event_type"] == "team.worker_recruited"]
    done_by = {e["agent_id"] for e in evs if e["event_type"] == "task.completed"}
    assert ag["dev_a"]["id"] not in done_by


async def test_old_databases_get_permanent_teams(env: Env) -> None:
    """Migration 0008 default: every team that exists without a kind is permanent (nothing the owner made changes)."""
    org = await make_org(env)
    team = (await env.api("GET", f"/teams/{org['team']['id']}")).json()
    assert team["kind"] == "permanent" and team["mission_id"] is None
    assert (await detail(env, (await new_mission(env, org["team"]["id"], auto_approve_plan=True))["id"]))["mission"][
        "formation"
    ] == "fixed"
