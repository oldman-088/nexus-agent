"""A worker's session survives the process: it continues from its last saved step and never repeats a platform action.

Also here: the platform tools a worker reaches through the chat runtime's tool layer (memory, MCP-like tools), with
their permissions and approval rules, and the ``delete`` file tool. The model is a script; the "crash" is the engine's
tasks being cancelled with nothing recorded, then a normal startup recovery."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from app.db.models import McpServer, Organization
from app.tools.registry import ToolContext, ToolDef
from app.workforce import engine
from app.workforce import prompts as P
from app.workforce.checkpoints import Checkpoints
from sqlalchemy import select

from .conftest import Env
from .fakes_team import FuncConnection
from .team_helpers import drive, events, make_team, new_mission
from .test_d_worker_session import STEPS, Script, act, go
from .test_m3_verification import GOOD, Checker

WRITE = act("write", path="calc.py", content=GOOD)


class Hang(Script):
    """Serves its steps, then blocks the worker for good: the point where the process "dies"."""

    def __init__(self, steps: list[str]) -> None:
        super().__init__(steps)
        self.dead = asyncio.Event()


class HangingConnection(FuncConnection):
    def __init__(self, script: Hang) -> None:
        super().__init__(script, 5)
        self.hang = script

    async def stream(self, request: Any) -> Any:
        user = request.messages[-1].content
        if user.splitlines()[0] == P.WORKER and not self.hang.steps:
            self.hang.prompts.append(user)
            self.hang.dead.set()
            await asyncio.sleep(3600)
        async for chunk in super().stream(request):
            yield chunk


def use(env: Env, conn: Any) -> None:
    async def build(_s: Any, _row: Any) -> Any:
        return conn

    env.c.workforce.d.build_connection = build
    env.c.workforce.d.verifier = Checker()


async def crash_and_restart(env: Env) -> None:
    await env.c.workforce.shutdown()
    env.c.workforce._shutting_down = False
    await env.c.workforce.recover()


async def grant(env: Env, team: Any, *tools: str, **extra: Any) -> None:
    for c in team["coders"]:
        spec = (await env.api("GET", f"/agents/{c['id']}")).json()["spec"]
        r = await env.api("PUT", f"/agents/{c['id']}", json={"spec": {**spec, "tools": list(tools), **extra}})
        assert r.status_code == 200, r.text


TICKET = "mcp__tracker__create"


async def plug(env: Env, handler: Any) -> None:
    """Add one tool the way an MCP server's tools are added: not read-only, approval required."""
    async with env.c.db.session() as session:
        org = (await session.execute(select(Organization.id))).scalars().first()
        session.add(
            McpServer(
                id="mcp_test",
                organization_id=org,
                name="Tracker",
                slug="tracker",
                transport="http",
                url="http://127.0.0.1:9/mcp",  # never contacted: the tool below answers in its place
                tools=[{"name": "create"}],
            )
        )
        await session.commit()
    tool = ToolDef(
        TICKET,
        "Create a ticket in the tracker.",
        {"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"]},
        handler,
        requires_approval=True,
        risk="medium",
    )

    async def extra(_org: str) -> dict[str, ToolDef]:
        return {tool.name: tool}

    assert env.c.workforce.d.tools is not None
    env.c.workforce.d.tools.extra_tools = extra


async def mission(env: Env, team: Any, script: Script) -> dict[str, Any]:
    """Run one mission with this team (its grants kept) and the scripted model."""
    use(env, FuncConnection(script, 5))
    m = await new_mission(env, team["team"]["id"], objective="Write an add function", **STEPS)
    return await drive(env, m["id"])


def tool_events(evs: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [e for e in evs if e["event_type"] == f"tool.execution.{kind}"]


async def test_after_a_crash_the_session_continues_from_its_last_step(env: Env) -> None:
    team = await make_team(env, coders=1, delay=5)
    script = Hang([act("list"), WRITE])
    use(env, HangingConnection(script))
    m = await new_mission(env, team["team"]["id"], objective="Write an add function", **STEPS)
    running = asyncio.create_task(drive(env, m["id"]))
    await asyncio.wait_for(script.dead.wait(), 30)
    running.cancel()
    asked_before = len(script.prompts)

    after = Script(["FINAL: finished after the restart"])
    use(env, FuncConnection(after, 5))
    await crash_and_restart(env)
    d = await drive(env, m["id"])

    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert d["tasks"][0]["attempts"] == 1  # the same attempt, not a new one
    assert asked_before == 3 and len(after.prompts) == 1  # steps 1 and 2 were not asked again
    assert "Step 2: write" in after.prompts[0] and "Step 1: list" in after.prompts[0]
    content = (await env.api("GET", f"/missions/{m['id']}/files/calc.py")).json()["content"]
    assert content == GOOD  # written before the crash, delivered after it
    assert not (env.c.workforce.d.checkpoints.root / m["id"]).exists()  # nothing is left behind


async def test_a_platform_action_cut_off_by_a_crash_is_never_run_twice(env: Env) -> None:
    calls: list[str] = []
    started = asyncio.Event()

    async def handler(args: dict[str, Any], _ctx: ToolContext) -> dict[str, Any]:
        calls.append(args["title"])
        started.set()
        await asyncio.sleep(3600)  # done outside NEXUS, the answer never recorded
        return {}

    team = await make_team(env, coders=1, delay=5)
    await plug(env, handler)
    await grant(env, team, TICKET)
    use(env, FuncConnection(Script([act(TICKET, title="once")]), 5))
    m = await new_mission(env, team["team"]["id"], objective="Write an add function", **STEPS)
    running = asyncio.create_task(drive(env, m["id"]))
    await asyncio.wait_for(started.wait(), 30)
    running.cancel()

    after = Script([WRITE, "FINAL: ok"])
    use(env, FuncConnection(after, 5))
    await crash_and_restart(env)
    d = await drive(env, m["id"])

    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert calls == ["once"]
    assert "outcome_unknown" in after.prompts[0]  # the worker is told it may already have happened


async def test_an_approved_tool_runs_once_and_is_recorded_on_the_task(env: Env) -> None:
    calls: list[str] = []

    async def handler(args: dict[str, Any], _ctx: ToolContext) -> dict[str, Any]:
        calls.append(args["title"])
        return {"ticket": 7}

    team = await make_team(env, coders=1, delay=5)
    await plug(env, handler)
    await grant(env, team, TICKET)
    script = Script([act(TICKET, title="a"), WRITE, "FINAL: ok"])
    d = await mission(env, team, script)
    assert d["mission"]["status"] == "completed" and calls == ["a"]
    assert f'"tool": "{TICKET}"' in script.prompts[0] and '"ticket": 7' in script.prompts[1]
    done = tool_events(await events(env, d["mission"]["run_id"]), "completed")
    assert done[0]["payload"]["tool"] == f"workforce.{TICKET}" and done[0]["task_id"] == d["tasks"][0]["id"]
    run = (await env.api("GET", f"/runs/{d['mission']['run_id']}")).json()["run"]
    assert run["status"] == "completed"  # the tool layer did not take over the mission's run


async def test_a_tool_the_owner_rejects_does_not_run(env: Env) -> None:
    async def handler(_a: dict[str, Any], _c: ToolContext) -> dict[str, Any]:
        raise AssertionError("must not run")

    team = await make_team(env, coders=1, delay=5)
    await plug(env, handler)
    await grant(env, team, TICKET)
    script = Script([act(TICKET, title="a"), WRITE, "FINAL: ok"])
    use(env, FuncConnection(script, 5))
    m = await new_mission(env, team["team"]["id"], objective="Write an add function", **STEPS)
    d = await drive(env, m["id"], decide=lambda a: a["tool"] != TICKET)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    failed = tool_events(await events(env, d["mission"]["run_id"]), "failed")
    assert [e["payload"]["code"] for e in failed] == ["rejected"]
    assert "rejected this action" in script.prompts[1]


async def test_platform_tools_obey_the_agents_tool_list_and_permissions(env: Env) -> None:
    team = await make_team(env, coders=1, delay=5)
    await grant(env, team, "memory_save", permissions={"deny_tools": ["memory_save"]})
    script = Script(
        [
            act("memory_search", query="x"),  # not in the agent's list
            act("memory_save", scope="agent", content="x"),  # listed, but denied
            act("shell", command="id"),  # a chat sandbox tool: not offered to workers at all
            WRITE,
            "FINAL: ok",
        ]
    )
    d = await mission(env, team, script)
    assert d["mission"]["status"] == "completed"
    failed = tool_events(await events(env, d["mission"]["run_id"]), "failed")
    assert [e["payload"]["code"] for e in failed] == ["not_allowed", "permission_denied", "unknown_tool"]


async def test_a_worker_remembers_and_finds_it_again_in_a_later_mission(env: Env) -> None:
    team = await make_team(env, coders=1, delay=5)
    await grant(env, team, "memory_save", "memory_search")
    first = Script(
        [
            act("memory_save", scope="agent", content="the release branch is named stable"),
            act("memory_save", scope="user", content="not mine to write"),
            WRITE,
            "FINAL: ok",
        ]
    )
    use(env, FuncConnection(first, 5))
    d = await drive(env, (await new_mission(env, team["team"]["id"], objective="Write add", **STEPS))["id"])
    assert d["mission"]["status"] == "completed"
    assert "not_allowed" in first.prompts[2]
    second = Script(
        [act("memory_search", query="release branch name"), act("write", path="notes.txt", content="x\n"), "FINAL: ok"]
    )
    use(env, FuncConnection(second, 5))
    d = await drive(env, (await new_mission(env, team["team"]["id"], objective="Write add", **STEPS))["id"])
    assert d["mission"]["status"] == "completed"
    assert "the release branch is named stable" in second.prompts[1]


async def test_delete_removes_a_file_from_the_change_and_from_the_sandbox_copy(env: Env) -> None:
    script = Script(
        [
            act("delete", path="nope.py"),
            act("delete", path="../x"),
            act("delete", path="README.md"),
            act("read", path="README.md"),
            WRITE,
            act("run", commands=["python3 calc.py"]),
            "FINAL: ok",
        ]
    )
    chk = Checker()
    d = await go(env, script, chk)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert all("README.md" not in dict(files) for _dir, files, _c in chk.calls)
    files = (await env.api("GET", f"/missions/{d['mission']['id']}/files")).json()
    assert "README.md" not in str(files) and "calc.py" in str(files)
    assert "does not exist" in script.prompts[4]


def test_a_checkpoint_is_private_and_only_the_same_attempt_gets_it(tmp_path: Any) -> None:
    store = Checkpoints(tmp_path / "sessions")
    ident = {"attempt": 1, "agent": "a"}
    store.save("m", "t", ident, {"n": 2})
    assert store.load("m", "t", ident) == {"ident": ident, "state": {"n": 2}}
    assert (tmp_path / "sessions" / "m" / "t.json").stat().st_mode & 0o077 == 0
    assert store.load("m", "t", {"attempt": 2, "agent": "a"}) is None
    (tmp_path / "sessions" / "m" / "t.json").write_text("{half", encoding="utf-8")
    assert store.load("m", "t") is None
    store.drop_mission("m")
    assert not (tmp_path / "sessions" / "m").exists()


async def test_pause_stops_between_steps_and_resume_continues_the_same_session(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The engine looks at the mission only now and then: the pause must reach the session without waiting for that.
    monkeypatch.setattr(engine, "TICK_S", 5.0)
    asked, release = asyncio.Event(), asyncio.Event()

    class Held(FuncConnection):
        async def stream(self, request: Any) -> Any:
            if request.messages[-1].content.splitlines()[0] == P.WORKER and not release.is_set():
                asked.set()
                await release.wait()
            async for chunk in super().stream(request):
                yield chunk

    team = await make_team(env, coders=1, delay=5)
    script = Script([act("list"), WRITE, "FINAL: done after the pause"])
    use(env, Held(script, 5))
    m = await new_mission(env, team["team"]["id"], objective="Write an add function", **STEPS)
    driver = asyncio.create_task(drive(env, m["id"]))
    await asyncio.wait_for(asked.wait(), 30)
    driver.cancel()
    assert (await env.api("POST", f"/missions/{m['id']}/pause")).status_code == 200
    release.set()  # the step in progress finishes; no further step may start
    for _ in range(200):
        if not env.c.workforce.is_live(m["id"]):
            break
        await asyncio.sleep(0.05)
    assert not env.c.workforce.is_live(m["id"]) and len(script.prompts) == 1
    assert (await env.api("POST", f"/missions/{m['id']}/resume")).status_code == 200
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert d["tasks"][0]["attempts"] == 1 and len(script.prompts) == 3  # step 1 was not asked again
    assert "Step 1: list" in script.prompts[1]


def test_restarting_again_and_again_without_progress_stops_resuming(tmp_path: Any) -> None:
    store = Checkpoints(tmp_path)
    store.save("m", "t", {"attempt": 1}, {"n": 2})
    assert [store.take_resume("m", "t", 1) for _ in range(5)] == [True, True, True, False, False]
    store.save("m", "t", {"attempt": 1}, {"n": 2})
    assert store.take_resume("m", "t", 1)
    store.save("m", "t", {"attempt": 1}, {"n": 3})  # a step was finished: the count starts again
    assert [store.take_resume("m", "t", 1) for _ in range(3)] == [True] * 3
    assert not store.take_resume("m", "t", 2)


async def test_checks_waiting_their_turn_are_not_taken_for_a_stalled_worker(env: Env) -> None:
    class Slow(Checker):
        async def run(self, *a: Any) -> Any:
            await asyncio.sleep(2.5)
            return await super().run(*a)

    script = Script([WRITE, act("run", commands=["python3 calc.py"]), "FINAL: ok"])
    team = await make_team(env, coders=1, delay=5)
    use(env, FuncConnection(script, 5))
    env.c.workforce.d.verifier = Slow()
    m = await new_mission(
        env, team["team"]["id"], objective="Write an add function", limits={"worker_steps": 5, "stall_s": 2}
    )
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert d["tasks"][0]["attempts"] == 1
    evs = await events(env, d["mission"]["run_id"])
    assert not [e for e in evs if e["event_type"] == "task.failed"]


async def test_a_recovery_decision_is_audited(env: Env) -> None:
    team = await make_team(env, coders=1, delay=5)
    script = Hang([act("list"), WRITE])
    use(env, HangingConnection(script))
    m = await new_mission(env, team["team"]["id"], objective="Write an add function", **STEPS)
    running = asyncio.create_task(drive(env, m["id"]))
    await asyncio.wait_for(script.dead.wait(), 30)
    running.cancel()

    use(env, FuncConnection(Script(["FINAL: done"]), 5))
    await crash_and_restart(env)
    d = await drive(env, m["id"])

    entries = (await env.api("GET", "/audit")).json()["entries"]
    decided = [e["details"] for e in entries if e["action"] == "recovery.task"]
    assert [x["decision"] for x in decided] == ["continue_session"], decided
    assert decided[0]["task_id"] == d["tasks"][0]["id"]


async def test_a_cancelled_mission_is_not_resumed_after_restart(env: Env) -> None:
    team = await make_team(env, coders=1, delay=5)
    script = Hang([act("list"), WRITE])
    use(env, HangingConnection(script))
    m = await new_mission(env, team["team"]["id"], objective="Write an add function", **STEPS)
    running = asyncio.create_task(drive(env, m["id"]))
    await asyncio.wait_for(script.dead.wait(), 30)
    running.cancel()
    assert (await env.api("POST", f"/missions/{m['id']}/cancel")).status_code == 200

    after = Script([])
    use(env, FuncConnection(after, 5))
    await crash_and_restart(env)
    await asyncio.sleep(1.5)
    d = (await env.api("GET", f"/missions/{m['id']}")).json()
    assert d["mission"]["status"] == "cancelled" and after.prompts == []
    assert [t["status"] for t in d["tasks"]] == ["cancelled"], [t["status"] for t in d["tasks"]]
