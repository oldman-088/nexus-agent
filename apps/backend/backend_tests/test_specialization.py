"""Agent specialization, skills and responsibilities, and the specialist catalog (MOCK: scripted connections)."""

from __future__ import annotations

from app.agents.role_templates import PROFILES, TEMPLATES
from app.workforce import prompts as P

from .conftest import Env
from .team_helpers import drive, make_team, new_mission
from .test_formation import analysis, make_org, run_auto
from .test_parallel_execution import use_conn


async def test_specialization_skills_and_responsibilities_are_saved_cleaned_and_versioned(env: Env) -> None:
    conn = (
        await env.api("POST", "/connections", json={"kind": "custom", "name": "D", "config": {"engine": "demo"}})
    ).json()
    a = await env.make_agent(
        name="Sec",
        connection_id=conn["id"],
        specialization="Application security",
        skills=[" Pentest ", "pentest", "OWASP", ""],
        responsibilities="Review every change for vulnerabilities.",
    )
    assert a["spec"]["specialization"] == "Application security"
    assert a["spec"]["skills"] == ["pentest", "owasp"]  # trimmed, lower-cased, no duplicates, no empties
    again = await env.api("PUT", f"/agents/{a['id']}", json={"spec": {**a["spec"], "specialization": "Cloud security"}})
    assert again.status_code == 200 and again.json()["current_version"] == a["current_version"] + 1
    versions = (await env.api("GET", f"/agents/{a['id']}/versions")).json()["versions"]
    assert len(versions) == 2


async def test_old_agents_without_these_fields_still_load(env: Env) -> None:
    conn = (
        await env.api("POST", "/connections", json={"kind": "custom", "name": "D", "config": {"engine": "demo"}})
    ).json()
    a = await env.make_agent(name="Plain", connection_id=conn["id"])
    assert a["spec"]["specialization"] == "" and a["spec"]["skills"] == [] and a["spec"]["responsibilities"] == ""


async def test_a_worker_is_told_its_specialization_skills_and_responsibilities(env: Env) -> None:
    t = await make_team(env, coders=1)
    coder = t["coders"][0]
    spec = {
        **coder["spec"],
        "specialization": "Embedded firmware",
        "skills": ["c", "rtos"],
        "responsibilities": "Own the boot sequence.",
    }
    assert (await env.api("PUT", f"/agents/{coder['id']}", json={"spec": spec})).status_code == 200
    seen: list[str] = []

    def handler(user: str, system: str) -> str | None:
        if user.splitlines()[0] == P.WORKER:
            seen.append(system)
        return None

    use_conn(env, handler, delay_ms=5)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert seen and all("Specialization: Embedded firmware" in s and "Skills: c, rtos" in s for s in seen)
    assert all("Responsibilities: Own the boot sequence." in s for s in seen)


async def test_a_skill_registered_on_the_agent_makes_it_a_candidate_for_automatic_team_formation(env: Env) -> None:
    org = await make_org(env)
    writer = org["agents"]["writer"]
    assert (
        await env.api("PUT", f"/agents/{writer['id']}", json={"spec": {**writer["spec"], "skills": ["pentest"]}})
    ).status_code == 200
    # nobody has the role "cybersecurity", but this agent registered the skill the analysis asks for
    d = await run_auto(env, org, analysis("simple", ("cybersecurity", ["pentest"], 1)), "Audit the login")
    formed = d["mission"]["formed"]
    assert formed and [w["agent_id"] for w in formed["workers"]] == [writer["id"]], formed
    assert not formed.get("missing")


def test_the_catalog_has_a_specialist_and_a_team_profile_for_each_listed_discipline() -> None:
    assert {
        "architect",
        "frontend",
        "backend",
        "osint",
        "security",
        "designer",
        "qa",
        "devops",
        "writer",
        "analyst",
        "researcher",
        "coder",
    } <= set(TEMPLATES)
    assert {
        "software",
        "frontend",
        "backend",
        "research",
        "osint",
        "analysis",
        "cybersecurity",
        "design",
        "qa",
        "devops",
        "writing",
        "architecture",
    } <= set(PROFILES)
    for p in PROFILES.values():
        assert {p.manager, p.worker, p.reviewer} <= set(TEMPLATES)


async def test_every_specialist_tool_exists_and_security_and_design_cannot_run_code(env: Env) -> None:
    registered = {t["name"] for t in (await env.api("GET", "/tools")).json()["tools"]}
    for t in TEMPLATES.values():
        assert set(t.tools) <= registered, t.id
    assert not {"shell", "python_exec"} & set(TEMPLATES["security"].tools)  # a reviewer that only reads
    assert not {"shell", "python_exec"} & set(TEMPLATES["designer"].tools)
