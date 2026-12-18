"""The whole path from ONE message to the manager: classify, form a team with a squad leader, plan, work in
parallel, correct a failed check and a review, gate on the project's required check, deliver files and report.

The models are scripts (MOCK). The check command is either decided by a stand-in from the file text, or, when a Docker
daemon is there, really run by the sandbox verifier in a container (the files are real Python with real unit tests).
"""

from __future__ import annotations

import asyncio
import io
import json
import re
import zipfile
from typing import Any

import pytest
from app.workforce import prompts as P

from .conftest import Env
from .fakes_team import FuncConnection
from .team_helpers import detail, drive, events
from .test_auto_delegation import classifier, send, switch
from .test_formation import analysis, make_org
from .test_m3_verification import UNITTEST, Checker
from .test_mission_chat import conversation, reports_of
from .test_sandbox import needs_docker


def _module(name: str, body: str) -> str:
    return f'"""{name}."""\n\n\n{body}'


def _test(module: str, call: str, want: str) -> str:
    return (
        f"import unittest\n\nimport {module}\n\n\nclass {module.title()}Test(unittest.TestCase):\n"
        f"    def test_it(self):\n        self.assertEqual({module}.{call}, {want})\n"
    )


CALC_BUG = _module("calc", "def add(a, b):\n    return a - b  # BUG\n")
CALC = _module("calc", "def add(a, b):\n    return a + b\n")
GREET = _module("greet", "def hello(name):\n    return 'hello ' + name\n")
GREET_DOC = _module("greet", 'def hello(name):\n    """Greet by name."""\n    return "hello " + name\n')
README = "# Demo\n\n`calc.add` and `greet.hello`.\n"

PLAN = {
    "tasks": [
        {"id": "t1", "title": "Write calc", "description": "add()", "role": "backend", "depends_on": []},
        {"id": "t2", "title": "Write greet", "description": "hello()", "role": "backend", "depends_on": []},
        {"id": "t3", "title": "Write README", "description": "document", "role": "writer", "depends_on": ["t1", "t2"]},
    ]
}


class HeldFirstWorker(FuncConnection):
    """Holds t1's first worker request until t2 has started: t1 cannot finish before t2 begins, whatever the machine's
    speed. An engine that ran them one after the other never starts t2, the hold times out and the mission fails."""

    def __init__(self, handler: Any) -> None:
        super().__init__(handler, 0)
        self.release = asyncio.Event()
        self.held = False

    async def stream(self, request: Any) -> Any:
        user = next(m.content for m in reversed(request.messages) if m.role == "user")
        if user.splitlines()[0] == P.WORKER and P.field(user, "Task key") == "t1" and not self.held:
            self.held = True
            await asyncio.wait_for(self.release.wait(), 30)
        async for chunk in super().stream(request):
            yield chunk


async def release_when_t2_starts(env: Env, mission_id: str, release: asyncio.Event) -> None:
    while True:
        d = await detail(env, mission_id)
        ids = {t["key"]: t["id"] for t in d["tasks"]}
        if "t2" in ids and d["mission"].get("run_id"):
            evs = await events(env, d["mission"]["run_id"])
            if any(e["event_type"] == "task.started" and e["task_id"] == ids["t2"] for e in evs):
                release.set()
                return
        await asyncio.sleep(0.05)


class Model:
    """Plays every role. t1 is wrong the first time (the check must catch it), t2 is sent back once by the
    reviewer. ``steps``: the worker writes file by file in a session instead of answering once."""

    def __init__(self, steps: bool) -> None:
        self.steps = steps
        self.worker: list[tuple[str, int, str]] = []  # (task key, attempt, prompt)
        self.reviews: list[str] = []
        self.briefed: list[str] = []
        self.reported: list[str] = []

    def files(self, key: str, attempt: int) -> dict[str, str]:
        if key == "t1":
            return {
                "calc.py": CALC_BUG if attempt == 1 else CALC,
                "test_calc.py": _test("calc", "add(2, 3)", "5"),
            }
        if key == "t2":
            code = GREET if attempt == 1 else GREET_DOC
            return {"greet.py": code, "test_greet.py": _test("greet", "hello('a')", "'hello a'")}
        return {"README.md": README}

    def __call__(self, user: str, system: str) -> str | None:
        head = user.splitlines()[0]
        if head == P.FORMATION:
            return analysis("complex", ("backend", ["python"], 2), ("writer", ["docs"], 1))
        if head == P.PLANNER:
            return json.dumps(PLAN)
        if head == P.LEAD_BRIEF:
            self.briefed.append(user)
            return "Keep it small and tested."
        if head == P.SQUAD_REPORT:
            self.reported.append(user)
            return "The squad delivered its parts."
        if head == P.WORKER:
            key, attempt = P.field(user, "Task key"), int(P.field(user, "Attempt") or 1)
            self.worker.append((key, attempt, user))
            files = self.files(key, attempt)
            if not self.steps:
                body: dict[str, Any] = {
                    "summary": f"did {key}",
                    "files": [{"path": p, "content": c} for p, c in files.items()],
                }
                return json.dumps(body)
            written = set(re.findall(r"^Step \d+: write .*?\"path\": \"([^\"]+)\"", user, re.M))
            for path, content in files.items():
                if path not in written:
                    return "ACTION: " + json.dumps({"tool": "write", "input": {"path": path, "content": content}})
            if key != "t3" and not re.search(r"^Step \d+: run ", user, re.M):  # it checks its own work first
                return "ACTION: " + json.dumps({"tool": "run", "input": {"commands": [UNITTEST]}})
            return f"FINAL: did {key}"
        if head == P.REVIEWER:
            self.reviews.append(user)
            if "def hello" in user and "Greet by name" not in user:
                return json.dumps(
                    {"verdict": "request_changes", "summary": "hello() needs a docstring", "comments": []}
                )
            return json.dumps({"verdict": "approve", "summary": "ok", "comments": []})
        return None


async def run_full_path(env: Env, *, worker_steps: int) -> None:
    org = await make_org(env)
    agents = org["agents"]
    # a permanent squad with its own leader: its worker is briefed by the leader inside the formed team
    lead = await env.make_agent(name="Squad Lead", connection_id=org["connection"]["id"], role="Team leader")
    r = await env.api(
        "POST",
        "/teams",
        json={
            "name": "Backend squad",
            "pattern": "hierarchical",
            "limits": {},
            "members": [
                {"agent_id": agents["boss"]["id"], "role": "manager", "capabilities": ["planning"]},
                {"agent_id": lead["id"], "role": "leader", "capabilities": ["coordination"]},
                {"agent_id": agents["dev_a"]["id"], "role": "backend", "capabilities": ["python"]},
            ],
        },
    )
    assert r.status_code == 201, r.text
    if worker_steps:  # raised for this test only; the default stays 0. The formed team inherits the home team's limit
        body = (await env.api("GET", f"/teams/{org['team']['id']}")).json()
        members = [{k: m[k] for k in ("agent_id", "role", "capabilities")} for m in body["members"]]
        r = await env.api(
            "PUT",
            f"/teams/{org['team']['id']}",
            json={
                "name": "All hands",
                "pattern": "hierarchical",
                "limits": {"worker_steps": worker_steps},
                "members": members,
            },
        )
        assert r.status_code == 200, r.text
    r = await env.api("PUT", "/quality-settings", json={"required_checks": [UNITTEST]})
    assert r.status_code == 200, r.text

    model = Model(steps=worker_steps > 0)
    conn = HeldFirstWorker(classifier("team", then=model))

    async def build(_s: Any, _row: Any) -> FuncConnection:
        return conn

    env.c.workforce.d.build_connection = build
    conv = await conversation(env, agents["boss"]["id"])
    await switch(env, conv, True)

    # ONE message: classification and a mission, nothing else from the owner but approvals
    out = await send(env, conv, "Build a small calc and greeting package with documentation")
    assert out["delegation"]["decision"] == "team", out
    mid = out["delegation"]["mission"]["id"]
    watcher = asyncio.create_task(release_when_t2_starts(env, mid, conn.release))
    d = await drive(env, mid, wait_s=240)
    watcher.cancel()
    mission, tasks = d["mission"], {t["key"]: t for t in d["tasks"]}
    assert mission["status"] == "completed", (mission["error"], [(k, t["error"]) for k, t in tasks.items()])

    # team and leader
    formed = mission["formed"]
    assert mission["team_id"] != org["team"]["id"]
    assert {w["role"] for w in formed["workers"]} == {"backend", "writer"}
    assert [s["leader_name"] for s in formed["squads"]] == ["Squad Lead"], formed["squads"]
    assert model.briefed and model.reported
    assert any(key == "t1" and "Keep it small and tested." in prompt for key, _attempt, prompt in model.worker)

    # parallel work, and the dependent task after both
    evs = await events(env, mission["run_id"])
    first_start: dict[str, int] = {}  # the FIRST start: a retry starts a task again, which is not when it began
    completed: dict[str, int] = {}
    for i, e in enumerate(evs):
        if e["event_type"] == "task.started":
            first_start.setdefault(e["task_id"], i)
        elif e["event_type"] == "task.completed":
            completed[e["task_id"]] = i
    started = {k: first_start[t["id"]] for k, t in tasks.items()}
    done = {k: completed[t["id"]] for k, t in tasks.items()}
    assert max(started["t1"], started["t2"]) < min(done["t1"], done["t2"])  # t1 was held until t2 had started
    assert started["t3"] > max(done["t1"], done["t2"])

    # the required check stopped the wrong code, the reviewer sent the other change back, both were corrected
    assert tasks["t1"]["attempts"] == 2 and tasks["t2"]["attempts"] == 2 and tasks["t3"]["attempts"] == 1
    again = {key: prompt for key, attempt, prompt in model.worker if attempt == 2}
    assert "FAIL" in again["t1"] and "docstring" in again["t2"]
    assert not any("return a - b" in review for review in model.reviews)  # never reached the reviewer
    if worker_steps:
        used = {e["payload"]["tool"] for e in evs if e["event_type"] == "tool.execution.completed"}
        assert {"workforce.write", "workforce.run"} <= used
        # the worker saw the failing result of its own check before the gate ever judged the change
        assert any(key == "t1" and attempt == 1 and "FAIL" in prompt for key, attempt, prompt in model.worker)

    # downloadable deliverables: exactly the accepted versions
    r = await env.api("GET", f"/missions/{mid}/files.zip")
    assert r.status_code == 200, r.text
    got = zipfile.ZipFile(io.BytesIO(r.content))
    assert got.read("calc.py").decode() == CALC and got.read("greet.py").decode() == GREET_DOC
    assert got.read("README.md").decode() == README

    # the report, once, in the conversation the request came from
    reports = await reports_of(env, conv)
    assert len(reports) == 1
    assert all(k in reports[0]["content"] for k in tasks) and "✅ completed" in reports[0]["content"]


@pytest.mark.parametrize("worker_steps", [0, 8])
async def test_one_message_to_the_manager_ends_in_checked_reviewed_files(env: Env, worker_steps: int) -> None:
    env.c.workforce.d.verifier = Checker()
    await run_full_path(env, worker_steps=worker_steps)


@needs_docker
@pytest.mark.parametrize("worker_steps", [0, 8])
async def test_the_same_path_with_the_checks_really_run_in_containers(env: Env, worker_steps: int) -> None:
    assert env.c.workforce.d.verifier is not None  # the app's own sandbox verifier, not replaced
    await run_full_path(env, worker_steps=worker_steps)
