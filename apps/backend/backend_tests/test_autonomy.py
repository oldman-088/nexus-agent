"""The team runs by itself: messages are tracked and never doubled, a stalled worker is replaced, work goes on."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from app.connections.base import GenerationChunk, GenerationRequest

from .conftest import Env
from .fakes_team import FuncConnection
from .team_helpers import detail, drive, events, make_team, new_mission


class HangOnce(FuncConnection):
    """The first worker call never answers (a worker whose browser window froze)."""

    def __init__(self) -> None:
        super().__init__(lambda _u, _s: None, 0)
        self.hung = 0

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        user = next((m.content for m in reversed(request.messages) if m.role == "user"), "")
        if "Task key:" in user and "[hang-once]" in user and not self.hung:
            self.hung += 1
            await asyncio.sleep(3600)
        async for c in super().stream(request):
            yield c


async def test_assignments_and_reports_flow_through_the_message_bus_exactly_once(env: Env) -> None:
    t = await make_team(env, coders=2)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed"
    msgs = (await env.api("GET", f"/messages?mission_id={m['id']}&limit=500")).json()["messages"]
    manager = t["manager"]["id"]
    coders = {c["id"] for c in t["coders"]}
    assigns = [x for x in msgs if x["sender_agent_id"] == manager and x["recipient_agent_id"] in coders]
    reports = [x for x in msgs if x["recipient_agent_id"] == manager and x["sender_agent_id"] in coders]
    n = len(d["tasks"])
    assert len(assigns) == n and len(reports) == n  # one assignment and one report per task, no duplicates
    assert all(x["status"] == "acked" and x["acked_at"] for x in assigns)  # every assignment was confirmed
    assert all(x["content"].split(": ", 1)[1].startswith("DONE") for x in reports)
    assert {x["recipient_agent_id"] for x in assigns} == coders  # both workers received work


async def test_retrying_a_send_with_the_same_key_creates_one_message(env: Env) -> None:
    t = await make_team(env, coders=1)
    m = await new_mission(env, t["team"]["id"])
    body = {
        "kind": "direct",
        "content": "Change of plan: use tabs.",
        "recipient_agent_id": t["coders"][0]["id"],
        "mission_id": m["id"],
        "dedup_key": "owner-1",
    }
    a = (await env.api("POST", "/messages", json=body)).json()
    b = (await env.api("POST", "/messages", json=body)).json()
    assert a["id"] == b["id"]
    listed = (await env.api("GET", f"/messages?mission_id={m['id']}")).json()["messages"]
    assert [x["content"] for x in listed].count("Change of plan: use tabs.") == 1


async def test_inbox_delivers_once_and_ack_is_idempotent(env: Env) -> None:
    t = await make_team(env, coders=1)
    m = await new_mission(env, t["team"]["id"])
    worker = t["coders"][0]["id"]
    sent = (
        await env.api(
            "POST",
            "/messages",
            json={"kind": "direct", "content": "hello", "recipient_agent_id": worker, "mission_id": m["id"]},
        )
    ).json()
    assert sent["status"] == "sent"
    first = (await env.api("GET", f"/messages/inbox?agent_id={worker}")).json()["messages"]
    assert [x["id"] for x in first] == [sent["id"]] and first[0]["status"] == "delivered"
    ack1 = (await env.api("POST", f"/messages/{sent['id']}/ack")).json()
    ack2 = (await env.api("POST", f"/messages/{sent['id']}/ack")).json()
    assert ack1["status"] == "acked" and ack2["acked_at"] == ack1["acked_at"]
    assert (await env.api("GET", f"/messages/inbox?agent_id={worker}")).json()["messages"] == []  # nothing left


async def test_a_worker_that_stops_answering_is_replaced_and_the_task_still_finishes(env: Env) -> None:
    conn = HangOnce()

    async def build(_s: Any, _row: Any) -> HangOnce:
        return conn

    env.c.workforce.d.build_connection = build
    t = await make_team(env, coders=2, limits={"stall_s": 4, "max_retries": 2})
    m = await new_mission(env, t["team"]["id"], objective="Build it [hang-once]", auto_approve_plan=True)
    d = await drive(env, m["id"], wait_s=90)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert conn.hung == 1
    evs = await events(env, d["mission"]["run_id"])
    stalled = [e for e in evs if e["event_type"] == "task.failed" and e["payload"]["code"] == "STALLED"]
    assert len(stalled) == 1 and stalled[0]["payload"]["will_retry"] is True
    victim = next(x for x in (await detail(env, m["id"]))["tasks"] if x["id"] == stalled[0]["task_id"])
    assert victim["status"] == "completed"  # the task was taken back and finished
    done = [e for e in evs if e["event_type"] == "task.completed" and e["task_id"] == victim["id"]]
    assert len(done) == 1  # finished exactly once


async def test_recovery_never_merges_a_task_twice_when_the_process_died_after_the_merge(env: Env) -> None:
    from app.db.models import Mission, Task
    from sqlalchemy import select

    t = await make_team(env, coders=1)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed"
    merged_before = sorted(p["id"] for p in d["pull_requests"] if p["status"] == "merged")
    # Rewind to the instant after git and the PR row were updated but before the task row was: kill point.
    async with env.c.db.session() as s:
        last = (
            (await s.execute(select(Task).where(Task.mission_id == m["id"]).order_by(Task.position.desc())))
            .scalars()
            .first()
        )
        assert last is not None
        last.status = "running"
        mission = await s.get(Mission, m["id"])
        assert mission is not None
        mission.status = "running"
        await s.commit()
    await env.c.workforce.recover()
    d2 = await drive(env, m["id"], wait_s=30)
    assert d2["mission"]["status"] == "completed"
    assert sorted(p["id"] for p in d2["pull_requests"] if p["status"] == "merged") == merged_before  # nothing doubled
    assert len(d2["pull_requests"]) == len(d["pull_requests"])  # and no new pull request was opened


class DropFirstCall(FuncConnection):
    """The browser tab drops right as the first prompt is sent (nothing came back)."""

    def __init__(self) -> None:
        super().__init__(lambda _u, _s: None, 0)
        self.calls = 0

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        from app.connections.base import ConnectionFailure

        self.calls += 1
        if self.calls == 1:
            raise ConnectionFailure("UNCERTAIN_SUBMISSION", "The tab disconnected.", uncertain=True)
        async for c in super().stream(request):
            yield c


async def test_a_link_failure_with_no_answer_is_sent_again_after_a_wait(env: Env) -> None:
    conn = DropFirstCall()

    async def build(_s: Any, _row: Any) -> DropFirstCall:
        return conn

    env.c.workforce.d.build_connection = build
    t = await make_team(env, coders=1, limits={"call_retries": 2, "call_retry_wait_s": 0})
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed", d["mission"][
        "error"
    ]  # the planner's first call was lost, then resent
    assert d["mission"]["replans"] == 0 and conn.calls > 1


def test_broken_worker_json_is_rescued_by_its_keys() -> None:
    from app.workforce.plan import extract_json, lenient_worker_json

    broken = (
        '{"summary":"adds greet","files":[{"path":"greet.py","content":"def greet(n):\\n    return "Hello, " + n"},'
        '{"path":"a/b.txt","content":"x\\ty"}]}'
    )
    try:
        extract_json(broken)
        raise AssertionError("should not be valid JSON")
    except ValueError:
        pass
    got = lenient_worker_json(broken)
    assert got is not None and got["summary"] == "adds greet"
    assert got["files"] == [
        {"path": "greet.py", "content": 'def greet(n):\n    return "Hello, " + n'},
        {"path": "a/b.txt", "content": "x\ty"},
    ]
    fenced = '```json\n{"summary":"s","files":[{"path":"m.py","content":"print("hi")"}]}\n```'
    assert lenient_worker_json(fenced)["files"] == [{"path": "m.py", "content": 'print("hi")'}]  # type: ignore[index]
    assert lenient_worker_json("sorry, I cannot do that") is None
