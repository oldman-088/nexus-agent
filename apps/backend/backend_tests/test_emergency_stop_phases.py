"""The emergency stop also cuts the calls that are not a worker's task: planning, forming a team, planning again,
the final summary. Each is held open, stopped, checked to be cancelled, and the mission is resumed (MOCK)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from app.workforce import prompts as P

from .conftest import Env
from .team_helpers import detail, drive
from .test_formation import analysis, make_org, use_func


async def _until(ready: Any, what: str) -> None:
    for _ in range(600):
        if ready():
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"never happened: {what}")


class Team:
    """Plays every role; the calls whose first line is in ``held`` never answer until they are released."""

    def __init__(self, *, failing_first_task: bool = False) -> None:
        self.held: set[str] = set()
        self.started: list[str] = []
        self.cancelled: list[str] = []
        self.failing = failing_first_task

    def __call__(self, user: str, system: str) -> str | None:
        head = user.splitlines()[0]
        if head == P.FORMATION:
            return analysis("simple", ("backend", ["python"], 1))
        if head in (P.PLANNER, P.REPLAN):
            key = "r1" if head == P.REPLAN else "t1"
            task = {"id": key, "title": f"Do {key}", "description": "x", "role": "backend", "depends_on": []}
            return json.dumps({"tasks": [task]})
        if head == P.WORKER:
            if self.failing and P.field(user, "Task key") == "t1":
                return "not a result at all"
            return json.dumps({"summary": "done", "files": [{"path": "a.py", "content": "A = 1\n"}]})
        if head == P.REVIEWER:
            return json.dumps({"verdict": "approve", "summary": "ok", "comments": []})
        if head == P.AGGREGATOR:
            return "All done."
        return None

    def connect(self, env: Env) -> None:
        conn = use_func(env, self)
        answer = conn.stream

        async def stream(request: Any) -> AsyncIterator[Any]:
            head = next(m.content for m in request.messages if m.role == "user").splitlines()[0]
            self.started.append(head)
            if head in self.held:
                try:
                    await asyncio.sleep(3600)
                except asyncio.CancelledError:
                    self.cancelled.append(head)
                    raise
            async for chunk in answer(request):
                yield chunk

        conn.stream = stream  # type: ignore[method-assign]


@pytest.mark.parametrize(
    ("phase", "formation"),
    [(P.PLANNER, "fixed"), (P.FORMATION, "auto"), (P.REPLAN, "fixed"), (P.AGGREGATOR, "fixed")],
    ids=["planning", "forming the team", "planning again", "final summary"],
)
async def test_a_managers_call_is_cut_by_the_stop_and_the_mission_resumes(env: Env, phase: str, formation: str) -> None:
    org = await make_org(env)
    team = Team(failing_first_task=phase == P.REPLAN)
    team.held = {phase}
    team.connect(env)
    body = {"team_id": org["team"]["id"], "title": "t", "objective": "Write a.py", "formation": formation}
    body |= {"auto_approve_plan": True, "limits": {"max_retries": 0, "retry_backoff_s": 0}}
    r = await env.api("POST", "/missions", json=body)
    assert r.status_code == 201, r.text
    mid = r.json().get("id") or r.json()["mission"]["id"]
    for _ in range(600):  # the owner approves each merge on the way to the call under test
        if phase in team.started:
            break
        for a in (await env.api("GET", "/approvals")).json()["approvals"]:
            await env.api("POST", f"/approvals/{a['id']}/approve", json={"reason": "ok"})
        await asyncio.sleep(0.02)
    else:
        raise AssertionError(f"never reached {phase}: {team.started}")

    r = await env.api("POST", "/system/emergency-stop", json={"engaged": True, "reason": "test"})
    assert r.status_code == 200, r.text
    await _until(lambda: phase in team.cancelled, "the call being cancelled")
    d = await drive(env, mid, until=("paused", "failed", "completed"))
    assert (d["mission"]["status"], d["mission"]["pause_reason"]) == ("paused", "emergency_stop"), d["mission"]
    calls = len(team.started)
    await asyncio.sleep(0.6)  # longer than the engine's tick: nothing may start on its own

    await env.api("POST", "/system/emergency-stop", json={"engaged": False})
    await asyncio.sleep(0.6)
    assert len(team.started) == calls, team.started[calls:]
    assert (await detail(env, mid))["mission"]["status"] == "paused"

    team.held = set()
    r = await env.api("POST", f"/missions/{mid}/resume")
    assert r.status_code == 200, r.text
    d = await drive(env, mid)
    assert d["mission"]["status"] in ("completed", "completed_with_warnings"), (d["mission"], d["tasks"])
    assert team.started.count(phase) == 2  # asked again once, after the owner resumed
