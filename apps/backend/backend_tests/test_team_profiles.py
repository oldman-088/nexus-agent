"""One browser profile per team member: nothing starts while a profile is not ready, and work is given out by how busy
a member's connection is, not only the member."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from app.workforce import readiness
from app.workforce.context import Member
from app.workforce.task_runner import TaskRunner

from .conftest import Env
from .team_helpers import detail, drive, make_team, new_mission


async def test_a_plan_is_not_approved_while_a_profile_is_not_ready(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    missing = ["Coder 1: WAITING_FOR_USER"]

    async def not_ready(*_a: Any) -> list[str]:
        return list(missing)

    monkeypatch.setattr(readiness, "not_ready", not_ready)
    t = await make_team(env, coders=1)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"], until=("awaiting_plan_approval",), approve_plan=False)
    assert d["mission"]["status"] == "awaiting_plan_approval"  # not started, although approval is automatic
    r = await env.api("POST", f"/missions/{m['id']}/approve-plan")
    assert r.status_code == 409 and "Coder 1" in r.text
    assert (await detail(env, m["id"]))["mission"]["status"] == "awaiting_plan_approval"
    missing.clear()
    assert (await env.api("POST", f"/missions/{m['id']}/approve-plan")).status_code == 200
    assert (await drive(env, m["id"]))["mission"]["status"] == "completed"


async def test_work_goes_to_the_member_whose_connection_is_free() -> None:
    def member(name: str, connection: str) -> Member:
        return Member(name, name, "coder", [], True, {"connection_id": connection}, "#000000")

    workers = [member("a", "tab-1"), member("b", "tab-1"), member("c", "tab-2")]
    runner = TaskRunner.__new__(TaskRunner)
    runner.c = SimpleNamespace(  # type: ignore[assignment]
        workers=workers, temporary=False, team_pattern="hierarchical", manager=None, doubtful_connections=set()
    )
    runner._eligible = lambda _task, _exhausted: workers  # type: ignore[method-assign]
    task: Any = SimpleNamespace(assigned_agent_id=None, role="coder", title="t")
    # "a" is busy, so "b" (idle itself, but on the same connection) would only wait behind it
    picked = await runner.pick_agent(task, {"a": 1})
    assert picked.agent_id == "c"
