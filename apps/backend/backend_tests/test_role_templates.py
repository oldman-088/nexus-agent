from __future__ import annotations

from app.agents.role_templates import PROFILES, TEMPLATES
from app.workforce import prompts as P
from app.workforce.plan import is_software_team, validate_tasks

from .conftest import Env


async def test_the_catalog_is_served_and_matches_the_module(env: Env) -> None:
    data = (await env.api("GET", "/agent-templates")).json()
    assert {t["id"] for t in data["templates"]} == set(TEMPLATES)
    assert {p["id"] for p in data["team_profiles"]} == set(PROFILES)
    coder = next(t for t in data["templates"] if t["id"] == "coder")
    assert coder["limits"] == {"max_steps": 50, "max_tool_calls": 60, "timeout_s": 3600}  # the original values


async def test_every_template_tool_is_a_registered_tool(env: Env) -> None:
    registered = {t["name"] for t in (await env.api("GET", "/tools")).json()["tools"]}
    for t in TEMPLATES.values():
        assert set(t.tools) <= registered, t.id


def test_profiles_only_use_known_templates() -> None:
    for p in PROFILES.values():
        assert {p.manager, p.worker, p.reviewer} <= set(TEMPLATES)
    assert PROFILES["software"].worker == "coder" and PROFILES["software"].worker_role == "coder"


def test_planner_prompt_keeps_the_contract_hint_only_for_software_teams() -> None:
    software = P.planner_prompt("x", [], [("coder", ["backend"])], 10)
    research = P.planner_prompt("x", [], [("researcher", ["sources"]), ("analyst", [])], 10)
    assert P.PLAN_FORMAT in software and P.CONTRACT_HINT in software
    assert P.PLAN_FORMAT_BASE in research and P.CONTRACT_HINT not in research


def test_contract_warning_is_for_software_teams_only() -> None:
    assert is_software_team({"frontend"}) and is_software_team({"coder"}) and not is_software_team({"analyst"})
    raw = [
        {"id": "f", "title": "UI screen", "role": "analyst"},
        {"id": "b", "title": "REST endpoint", "role": "analyst"},
    ]
    assert validate_tasks(raw, {"analyst"})[1] == []
    assert validate_tasks(raw, {"analyst", "coder"})[1] == ["missing_shared_contract"]


async def test_the_catalog_says_which_templates_need_the_sandbox(env: Env) -> None:
    data = {t["id"]: t for t in (await env.api("GET", "/agent-templates")).json()["templates"]}
    assert all(data[i]["requires_sandbox"] for i in ("coder", "analyst", "operator"))
    assert not data["researcher"]["requires_sandbox"] and not data["blank"]["requires_sandbox"]
