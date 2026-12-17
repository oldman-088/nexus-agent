"""Faults on the main path (objective -> manager -> plan -> workers -> review -> merge), each reproduced as it happens.

Every model call here is COUNTED and treated as paid: a test passes only when no work is bought twice. The demo model
would hide that (asking it again is free and gives the same answer), so the counts are asserted explicitly.
A "crash" cancels the engine without recording anything (what a killed process leaves behind), then the application's
own startup recovery runs."""

from __future__ import annotations

import asyncio
import json
import time
from collections import Counter
from collections.abc import Callable
from typing import Any

from app.db.models import PullRequest, TaskDependency
from app.workforce import prompts as P
from sqlalchemy import select

from .conftest import Env
from .fakes_team import FuncConnection
from .team_helpers import detail, drive, make_team, new_mission

APPROVE = json.dumps({"verdict": "approve", "summary": "ok", "comments": []})


def _task(key: str, title: str, *needs: str) -> dict[str, Any]:
    return {"id": key, "title": title, "description": f"{title}.", "role": "coder", "depends_on": list(needs)}


def files_reply(*files: tuple[str, str]) -> str:
    """A worker answer exactly as the prompt asks for it: the JSON object inside ONE ```json fence."""
    body = {"summary": "done", "files": [{"path": p, "content": c} for p, c in files]}
    return "```json\n" + json.dumps(body, indent=1) + "\n```"


class Paid:
    """A model whose every call costs: counts the calls of each role. ``reply(head, user)`` returns the answer."""

    def __init__(self, reply: Callable[[str, str], str | None]) -> None:
        self.reply = reply
        self.calls: Counter[str] = Counter()

    def __call__(self, user: str, _system: str) -> str | None:
        head = user.splitlines()[0]
        self.calls[head] += 1
        return self.reply(head, user)


def install(env: Env, model: Paid, *, planner_delay_s: float = 0.0) -> FuncConnection:
    conn = FuncConnection(model, 5)
    if planner_delay_s:
        original = conn.stream

        async def slow(request: Any) -> Any:
            if request.messages[-1].content.startswith(P.PLANNER):
                await asyncio.sleep(planner_delay_s)
            async for chunk in original(request):
                yield chunk

        conn.stream = slow  # type: ignore[method-assign]

    async def build(_s: Any, _row: Any) -> FuncConnection:
        return conn

    env.c.workforce.d.build_connection = build
    return conn


def one_task(head: str, _user: str) -> str | None:
    if head == P.PLANNER:
        return json.dumps({"tasks": [_task("t1", "Write calc")]})
    if head == P.WORKER:
        return files_reply(("calc.py", "def add(a, b):\n    return a + b\n"))
    if head == P.REVIEWER:
        return APPROVE
    return None


async def until(env: Env, mission_id: str, ok: Callable[[dict[str, Any]], bool], wait_s: float = 20.0) -> Any:
    deadline = time.monotonic() + wait_s
    d: dict[str, Any] = {}
    while time.monotonic() < deadline:
        d = await detail(env, mission_id)
        if ok(d):
            return d
        await asyncio.sleep(0.03)
    raise AssertionError(f"not reached: {d['mission']['status']} {[(t['key'], t['status']) for t in d['tasks']]}")


async def crash_and_restart(env: Env) -> None:
    engine = env.c.workforce
    await engine.shutdown()  # every engine task is cancelled, nothing more is recorded
    engine._shutting_down = False
    engine._tasks.clear()
    engine.live.clear()
    await engine.recover()


def waiting_for_merge(d: dict[str, Any]) -> bool:
    return any(p["status"] == "approved" for p in d["pull_requests"])


# ---------------------------------------------------------------------------------------------- 1. silent truncation
async def test_a_readme_with_code_blocks_is_merged_whole_with_every_other_file(env: Env) -> None:
    readme = "# Calc\n\n```bash\npip install calc\n```\n\n## Use\n\n```python\nadd(1, 2)\n```\n\nThe end.\n"

    def reply(head: str, user: str) -> str | None:
        if head == P.WORKER:
            return files_reply(("README.md", readme), ("calc.py", "def add(a, b):\n    return a + b\n"))
        return one_task(head, user)

    install(env, Paid(reply))
    t = await make_team(env, coders=1)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    got = await env.api("GET", f"/missions/{m['id']}/files/README.md")
    assert got.json()["content"] == readme
    assert (await env.api("GET", f"/missions/{m['id']}/files/calc.py")).status_code == 200


async def test_a_worker_answer_cut_off_in_the_middle_is_refused_not_merged(env: Env) -> None:
    whole = files_reply(("README.md", "# A\n" * 40), ("calc.py", "x = 1\n"))
    cut = whole[: whole.index("calc.py") + 20]  # the page stopped inside the second file

    def reply(head: str, user: str) -> str | None:
        return cut if head == P.WORKER else one_task(head, user)

    install(env, Paid(reply))
    t = await make_team(env, coders=1, limits={"max_retries": 0, "max_replans": 0})
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "failed"
    assert d["tasks"][0]["error"]["code"] == "BAD_WORKER_OUTPUT"
    assert d["pull_requests"] == []  # nothing half-written reached a pull request


# --------------------------------------------------------------------- 2. restart while the merge waits for the owner
async def test_restarting_while_the_merge_waits_for_the_owner_does_not_redo_the_task(env: Env) -> None:
    model = Paid(one_task)
    install(env, model)
    t = await make_team(env, coders=1)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    await until(env, m["id"], waiting_for_merge)
    await asyncio.sleep(0.2)  # the owner has been asked
    paid = dict(model.calls)
    for _ in range(4):  # the computer is restarted several times before the owner answers
        await crash_and_restart(env)
        await asyncio.sleep(0.5)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert model.calls[P.WORKER] == paid[P.WORKER] == 1  # the work was bought once
    assert model.calls[P.REVIEWER] == paid[P.REVIEWER] == 1  # and reviewed once
    assert [p["status"] for p in d["pull_requests"]] == ["merged"]  # one pull request, no orphans


async def test_a_merge_done_by_git_but_not_recorded_completes_the_task(env: Env) -> None:
    model = Paid(one_task)
    install(env, model)
    t = await make_team(env, coders=1)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    await until(env, m["id"], waiting_for_merge)
    await asyncio.sleep(0.2)
    repo = env.c.workforce.live[m["id"]].repo
    await env.c.workforce.shutdown()
    async with env.c.db.session() as s:
        branch = (await s.execute(select(PullRequest.branch))).scalar_one()
    await repo.merge(branch, "merged by git; the process died before the database was told")
    env.c.workforce._shutting_down = False
    env.c.workforce._tasks.clear()
    env.c.workforce.live.clear()
    await env.c.workforce.recover()
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert [p["status"] for p in d["pull_requests"]] == ["merged"]
    assert model.calls[P.WORKER] == 1 and model.calls[P.REVIEWER] == 1
    assert d["mission"]["replans"] == 0


async def test_a_worktree_left_by_a_killed_process_does_not_block_the_branch(tmp_path: Any) -> None:
    from app.software_team.gitrepo import Repo

    repo = Repo(tmp_path / "r")
    await repo.init("hi")
    await repo.git(["worktree", "add", "-q", "-B", "task/x-t1-g0-a1", str(tmp_path / "left"), "main"])
    sha = await repo.commit_branch("task/x-t1-g0-a1", [("a.py", "x = 1\n")], "t1")
    assert sha and await repo.read("a.py", "task/x-t1-g0-a1") == "x = 1\n"


# ------------------------------------------------------------------------------------------------ 3. path conflicts
async def test_a_file_where_a_folder_is_needed_is_sent_back_to_the_worker(env: Env) -> None:
    answers = [files_reply(("README.md/notes.py", "x = 1\n")), files_reply(("notes/a.py", "x = 1\n"))]

    def reply(head: str, user: str) -> str | None:
        if head == P.WORKER:
            return answers.pop(0)
        return one_task(head, user)

    install(env, Paid(reply))
    t = await make_team(env, coders=1, limits={"retry_backoff_s": 0})
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert d["tasks"][0]["attempts"] == 2
    evs = (await env.api("GET", f"/runs/{d['mission']['run_id']}/events?limit=2000")).json()["events"]
    failed = [e["payload"]["code"] for e in evs if e["event_type"] == "task.failed"]
    assert failed == ["PATH_CONFLICT"]


async def test_when_one_task_breaks_the_mission_no_other_worker_goes_on(env: Env, monkeypatch: Any) -> None:
    from app.workforce import task_runner

    started: list[str] = []
    in_call = asyncio.Event()
    after_failure: list[str] = []
    failed_at: list[float] = []

    def reply(head: str, user: str) -> str | None:
        if head == P.PLANNER:
            return json.dumps({"tasks": [_task("bad", "Break"), _task("slow", "Take time")]})
        if head == P.WORKER:
            return files_reply(("slow.py", "x = 1\n"))
        return one_task(head, user)

    model = Paid(reply)
    conn = install(env, model)
    original = conn.stream

    async def stream(request: Any) -> Any:
        text = request.messages[-1].content
        if text.startswith(P.WORKER) and "Take time" in text:
            started.append("slow")
            in_call.set()
            await asyncio.sleep(1.5)
            if failed_at:
                after_failure.append("slow answered after the mission failed")
        async for chunk in original(request):
            yield chunk

    conn.stream = stream  # type: ignore[method-assign]
    real = task_runner.TaskRunner._attempt

    async def attempt(self: Any, task: Any, *a: Any, **kw: Any) -> int:
        if task.key == "bad":
            await in_call.wait()  # the other worker is in the middle of its (paid) call
            raise RuntimeError("an unexpected fault in the engine")
        return await real(self, task, *a, **kw)

    monkeypatch.setattr(task_runner.TaskRunner, "_attempt", attempt)
    t = await make_team(env, coders=2)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await until(env, m["id"], lambda x: x["mission"]["status"] == "failed")
    failed_at.append(time.monotonic())
    await asyncio.sleep(2.5)
    d = await detail(env, m["id"])
    assert started == ["slow"]
    assert after_failure == [] and d["pull_requests"] == []  # it was stopped, it opened nothing afterwards
    assert all(t["status"] != "running" for t in d["tasks"]), d["tasks"]


# --------------------------------------------------------------------------------------- 4. pause while planning
async def test_a_pause_during_planning_holds_and_resuming_does_not_ask_the_planner_again(env: Env) -> None:
    model = Paid(one_task)
    install(env, model, planner_delay_s=1.0)
    t = await make_team(env, coders=1)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    await asyncio.sleep(0.3)
    r = await env.api("POST", f"/missions/{m['id']}/pause")
    assert r.status_code == 200, r.text
    await asyncio.sleep(1.5)  # the planner has answered meanwhile
    d = await detail(env, m["id"])
    assert d["mission"]["status"] == "paused" and d["tasks"] == [] and model.calls[P.WORKER] == 0
    assert (await env.api("POST", f"/missions/{m['id']}/resume")).status_code == 200
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert model.calls[P.PLANNER] == 1  # the answer already bought was used, not bought again


# --------------------------------------------------------------------------------------- 5. rejecting a replan
async def test_rejecting_a_replacement_plan_keeps_what_waited_for_the_failed_task_waiting(env: Env) -> None:
    order: list[str] = []
    replans: list[str] = []

    def reply(head: str, user: str) -> str | None:
        if head == P.PLANNER:
            return json.dumps({"tasks": [_task("a", "Base"), _task("b", "Broken", "a"), _task("c", "After", "b")]})
        if head == P.REPLAN:
            replans.append(user)
            key = f"r{len(replans)}"
            return json.dumps({"replacements": [_task(key, f"Replacement {len(replans)}")]})
        if head == P.WORKER:
            title = next(line for line in user.splitlines() if line.startswith("Task title: "))[12:]
            order.append(title)
            if title == "Broken":
                return "I cannot do this."
            return files_reply((f"{title.replace(' ', '_').lower()}.py", "x = 1\n"))
        return one_task(head, user)

    install(env, Paid(reply))
    t = await make_team(env, coders=1, limits={"max_retries": 0, "retry_backoff_s": 0})
    m = await new_mission(env, t["team"]["id"])
    await drive(env, m["id"], until=("awaiting_plan_approval",), approve_plan=False)
    await env.api("POST", f"/missions/{m['id']}/approve-plan")
    await drive(env, m["id"], until=("awaiting_plan_approval",), approve_plan=False, approve_tools=True)
    assert len(replans) == 1
    r = await env.api("POST", f"/missions/{m['id']}/reject-plan", json={"reason": "Split it differently"})
    assert r.status_code == 200, r.text
    d = await until(env, m["id"], lambda x: x["mission"]["status"] == "awaiting_plan_approval" and len(replans) == 2)
    assert "Split it differently" in replans[1]  # the replanner hears why its plan was rejected
    by_key = {x["key"]: x for x in d["tasks"]}
    assert "r1" not in by_key
    assert by_key["c"]["depends_on"] == [by_key["r2"]["id"]]  # c still waits, now for the new replacement
    async with env.c.db.session() as s:
        edges = (await s.execute(select(TaskDependency))).scalars().all()
    assert all(e.depends_on_task_id != by_key.get("r1", {}).get("id") for e in edges)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert order.index("Replacement 2") < order.index("After")


# --------------------------------------------------------------------- 6. an owner's decision while the engine exits
async def test_an_approval_given_while_the_engine_is_stopping_is_not_lost(env: Env, monkeypatch: Any) -> None:
    install(env, Paid(one_task))
    t = await make_team(env, coders=1)
    engine = env.c.workforce
    read = engine._mission

    async def slow_to_exit(ctx: Any) -> Any:
        m = await read(ctx)
        if m.status == "awaiting_plan_approval":
            await asyncio.sleep(0.3)  # the engine read "waiting" and is on its way out
        return m

    monkeypatch.setattr(engine, "_mission", slow_to_exit)
    m = await new_mission(env, t["team"]["id"])
    await until(env, m["id"], lambda x: x["mission"]["status"] == "awaiting_plan_approval")
    assert (await env.api("POST", f"/missions/{m['id']}/approve-plan")).status_code == 200
    d = await drive(env, m["id"], wait_s=20)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
