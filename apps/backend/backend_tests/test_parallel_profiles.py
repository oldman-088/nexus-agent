"""Two coders on two different profiles really work at the same time. Not by timing: each coder's request waits
until the other coder's request is in flight, so an engine (or a gate) that ran them one after the other would
never get past the meeting and the mission would fail."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from app.connections.base import GenerationChunk, GenerationRequest
from app.workforce import prompts as P

from .conftest import Env
from .fakes_team import FuncConnection
from .team_helpers import drive, new_mission
from .test_file_reply import plan_reply

MEET_S = 15.0


class Meeting:
    def __init__(self, parties: int, wait_s: float = MEET_S) -> None:
        self.parties, self.wait_s, self.here, self.all_here = parties, wait_s, set[str](), asyncio.Event()

    async def arrive(self, who: str) -> None:
        self.here.add(who)
        if len(self.here) >= self.parties:
            self.all_here.set()
        await asyncio.wait_for(self.all_here.wait(), self.wait_s)  # a serial engine times out here


class OnProfile(FuncConnection):
    def __init__(self, handler: Any, profile: str, meeting: Meeting) -> None:
        super().__init__(handler)
        self.slot_key = f"profile:{profile}"  # what the gate serializes on
        self.meeting = meeting

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        user = next(m.content for m in reversed(request.messages) if m.role == "user")
        if user.splitlines()[0] == P.WORKER:
            await self.meeting.arrive(self.slot_key)
        async for chunk in super().stream(request):
            yield chunk


async def run_two_coders(env: Env, profiles: tuple[str, str], meeting: Meeting) -> tuple[dict[str, Any], str, str]:

    def handler(user: str, _system: str) -> str | None:
        head = user.splitlines()[0]
        if head == P.PLANNER:
            return plan_reply(["a.py"], ["b.py"])
        if head == P.WORKER:
            key = P.field(user, "Task key")
            path = {"t1": "a.py", "t2": "b.py"}[key]
            return json.dumps({"summary": key, "files": [{"path": path, "content": f"{key} = 1\n"}]})
        if head == P.REVIEWER:
            return json.dumps({"verdict": "approve", "summary": "ok", "comments": []})
        return None

    conns: dict[str, OnProfile] = {}
    rows: dict[str, str] = {}
    slots = {"manager": "manager", "coder-a": profiles[0], "coder-b": profiles[1]}
    for name in ("manager", "coder-a", "coder-b"):
        row = (
            await env.api("POST", "/connections", json={"kind": "custom", "name": name, "config": {"engine": "demo"}})
        ).json()
        rows[row["id"]] = name
        conns[name] = OnProfile(handler, slots[name], meeting)

    async def build(_s: Any, row: Any) -> OnProfile:
        return conns[rows[row.id]]

    env.c.workforce.d.build_connection = build
    ids = {v: k for k, v in rows.items()}
    manager = await env.make_agent(name="Planner", connection_id=ids["manager"], role="Planner")
    coder_a = await env.make_agent(name="Coder A", connection_id=ids["coder-a"], role="Coder A")
    coder_b = await env.make_agent(name="Coder B", connection_id=ids["coder-b"], role="Coder B")
    reviewer = await env.make_agent(name="Reviewer", connection_id=ids["manager"], role="Reviewer")
    members = [
        {"agent_id": reviewer["id"], "role": "reviewer", "capabilities": []},
        {"agent_id": manager["id"], "role": "manager", "capabilities": ["planning"]},
        {"agent_id": coder_a["id"], "role": "coder", "capabilities": ["python"]},
        {"agent_id": coder_b["id"], "role": "coder", "capabilities": ["python"]},
    ]
    r = await env.api(
        "POST", "/teams", json={"name": "Two profiles", "pattern": "hierarchical", "limits": {}, "members": members}
    )
    assert r.status_code == 201, r.text
    m = await new_mission(env, r.json()["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    return d, coder_a["id"], coder_b["id"]


async def test_two_coders_on_two_profiles_work_at_the_same_time(env: Env) -> None:
    meeting = Meeting(2)
    d, a, b = await run_two_coders(env, ("coder-a", "coder-b"), meeting)
    assert d["mission"]["status"] == "completed", (d["mission"]["error"], [t["error"] for t in d["tasks"]])
    assert meeting.here == {"profile:coder-a", "profile:coder-b"}  # each coder was on its own profile
    assert {t["assigned_agent_id"] for t in d["tasks"]} == {a, b}


async def test_two_coders_on_one_profile_are_serialized_so_the_meeting_above_can_fail(env: Env) -> None:
    meeting = Meeting(2, wait_s=3)
    d, _a, _b = await run_two_coders(env, ("shared", "shared"), meeting)
    assert meeting.here == {"profile:shared"}  # only one request ever got through the gate at a time
    assert d["mission"]["status"] != "completed"
