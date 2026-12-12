"""The execution report: tasks, reviews, failures, connections and tokens, and a plain label on a mock run."""

from __future__ import annotations

from typing import Any

from .conftest import Env
from .team_helpers import drive, make_team, new_mission
from .test_d_worker_session import go
from .test_m3_verification import Checker
from .test_review_cycles import APPROVE, REJECT, Reviewed


async def _report(env: Env, mission_id: str) -> tuple[dict[str, Any], str]:
    data = (await env.api("GET", f"/missions/{mission_id}/report")).json()
    file = await env.api("GET", f"/missions/{mission_id}/report.md")
    assert file.status_code == 200 and "attachment" in file.headers["content-disposition"]
    return data, file.text


async def test_the_execution_report_lists_tasks_reviews_retries_and_failures(env: Env) -> None:
    d = await go(env, Reviewed([REJECT, APPROVE]), Checker())
    data, text = await _report(env, d["mission"]["id"])
    assert [(t["key"], t["status"], t["attempts"]) for t in data["tasks"]] == [("t1", "completed", 2)]
    assert [r["verdict"] for r in data["reviews"]] == ["request_changes", "approve"]
    assert any(i["type"] == "task.failed" and i["code"] == "CHANGES_REQUESTED" for i in data["incidents"])
    assert "request_changes. add() has no docstring" in text and "CHANGES_REQUESTED" in text


async def test_a_mission_on_the_demo_model_is_labelled_mock(env: Env) -> None:
    team = await make_team(env, coders=1)
    d = await drive(env, (await new_mission(env, team["team"]["id"], auto_approve_plan=True))["id"])
    data, text = await _report(env, d["mission"]["id"])
    assert data["mock"] is True and "**MOCK RUN" in text


async def test_the_report_names_each_provider_model_and_token_cost(env: Env) -> None:
    team = await make_team(env, coders=1)
    d = await drive(env, (await new_mission(env, team["team"]["id"], auto_approve_plan=True))["id"])
    data, text = await _report(env, d["mission"]["id"])
    [used] = data["connections"]
    assert used["name"] == "Demo" and used["calls"] >= 3 and used["provider"]
    if used["calls_with_usage"]:
        assert used["input_tokens"] > 0 and "tokens (reported for" in text
    else:
        assert "token usage not reported" in text
