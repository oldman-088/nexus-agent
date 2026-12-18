"""The file-reply parser. The three fixtures are replies copied from Arena through the bridge: inside the requested
~~~~~~~~ block, outside any block, and with prose around the block."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from app.connections.base import GenerationChunk, collect
from app.workforce import prompts as P
from app.workforce.reply import ReplyError, check_ownership, parse_file_reply, restore_blank_lines
from app.workforce.task_runner import TaskRunner

from .conftest import Env
from .fakes_team import FuncConnection
from .team_helpers import drive, make_team, new_mission

FIXTURES = Path(__file__).parent / "fixtures"


def real(name: str) -> str:
    return (FIXTURES / f"{name}.txt").read_text(encoding="utf-8")


def refused(text: str, **kw: bool) -> str:
    with pytest.raises(ReplyError) as error:
        parse_file_reply(text, **kw)
    return error.value.code


def test_a_real_reply_keeps_code_blocks_underscores_and_html() -> None:
    reply = parse_file_reply(real("arena_wrapped"), from_page=True)
    files = {f["path"]: f["content"] for f in reply.files}
    assert list(files) == ["README.md", "pkg/__init__.py"]
    assert "```bash\npip install x\n```" in files["README.md"] and files["README.md"].startswith("# Title\n")
    assert 'if __name__ == "__main__":\n    print(f("x"))\n' in files["pkg/__init__.py"]
    assert reply.summary.startswith("ملخص")


def test_a_real_reply_with_prose_around_it_and_many_files() -> None:
    reply = parse_file_reply(real("arena_prose_many_files"), from_page=True)
    assert [f["path"] for f in reply.files] == [f"pkg/mod{i}.py" for i in range(1, 9)]
    assert reply.delete == ["pkg/old.py"] and reply.run == ["python3 -m unittest -q"]


def test_a_real_reply_outside_a_block_is_refused_because_the_page_changed_it() -> None:
    mangled = real("arena_unwrapped")
    assert "def f(a):\nreturn" in mangled  # the indentation really is gone
    assert refused(mangled, from_page=True) == "NO_WRAPPER"


def test_broken_replies_are_refused_with_the_reason() -> None:
    whole = real("arena_wrapped")
    assert refused(whole[: whole.index("def f")], from_page=True) == "TRUNCATED_FILE"
    assert refused(whole.replace("<<<END REPLY>>>", ""), from_page=True) == "TRUNCATED_REPLY"
    assert refused(whole.replace("<<<END FILE>>>", "", 1), from_page=True) == "TRUNCATED_FILE"
    assert refused(whole.replace("<<<END FILE>>>", "<<<END FILE>>>\n<<<END FILE>>>", 1)) == "STRAY_END"
    assert refused(whole.replace("pkg/__init__.py", "README.md")) == "DUPLICATE_PATH"
    assert refused(whole.replace("<<<END FILE>>>", "<<<END FILE>>>\nnote", 1)) == "STRAY_TEXT"
    assert refused("Here is the code.") == "NO_SUMMARY"
    assert refused("<<<SUMMARY>>>\nx\n<<<END SUMMARY>>>\n<<<END REPLY>>>") == "NO_FILES"


def test_a_task_writes_only_its_files_and_leaves_existing_tests() -> None:
    reply = parse_file_reply(
        '<<<SUMMARY>>>\nx\n<<<END SUMMARY>>>\n<<<FILE path="tests/test_a.py">>>\nx\n<<<END FILE>>>\n<<<END REPLY>>>'
    )
    for owns, edits, existing, code in (
        (["a.py"], False, set(), "NOT_OWNED"),
        (["tests/test_a.py"], False, {"tests/test_a.py"}, "TEST_EDIT"),
    ):
        with pytest.raises(ReplyError) as error:
            check_ownership(reply, owns, edits, existing)
        assert error.value.code == code
    check_ownership(reply, ["tests/test_a.py"], True, {"tests/test_a.py"})
    check_ownership(reply, ["tests/test_a.py"], False, set())  # a new test
    check_ownership(reply, [], False, {"tests/test_a.py"})  # a plan that names no files limits nothing


# ------------------------------------------------------------------------------------------ inside a mission
def page_reply(path: str = "calc.py", closed: bool = True) -> str:
    """A reply as the bridge delivers it: the code block's label glued to the first marker."""
    body = f'text<<<SUMMARY>>>\ndone\n<<<END SUMMARY>>>\n<<<FILE path="{path}">>>\nx = 1\n<<<END FILE>>>\n'
    return body + "<<<END REPLY>>>" if closed else body


def plan_reply(*owns: list[str]) -> str:
    tasks = [
        {"id": f"t{i}", "title": f"Task {i}", "description": "Do it.", "role": "coder", "owns": o, "depends_on": []}
        for i, o in enumerate(owns, 1)
    ]
    return json.dumps({"tasks": tasks})


async def mission(env: Env, monkeypatch: pytest.MonkeyPatch, plan: list[str], worker: list[str]) -> Any:
    calls: list[str] = []

    async def from_page(*_a: Any) -> bool:
        return True

    def reply(user: str, _system: str) -> str | None:
        head = user.splitlines()[0]
        calls.append(user)
        if head == P.PLANNER:
            return plan.pop(0) if len(plan) > 1 else plan[0]
        if head == P.WORKER:
            return worker.pop(0) if len(worker) > 1 else worker[0]
        if head == P.REVIEWER:
            return json.dumps({"verdict": "approve", "summary": "ok", "comments": []})
        return None

    async def build(_s: Any, _row: Any) -> FuncConnection:
        return FuncConnection(reply, 5)

    monkeypatch.setattr(TaskRunner, "_from_page", from_page)
    env.c.workforce.d.build_connection = build
    t = await make_team(env, coders=1, limits={"max_replans": 0, "retry_backoff_s": 0})
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    return d, [c for c in calls if c.startswith(P.WORKER)], [c for c in calls if c.startswith(P.PLANNER)]


async def test_an_unreadable_reply_is_asked_again_once_with_the_reason(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    d, workers, _ = await mission(env, monkeypatch, [plan_reply(["calc.py"])], [page_reply(closed=False), page_reply()])
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert len(workers) == 2 and "<correction>" in workers[1] and "TRUNCATED_REPLY" in workers[1]
    assert workers[1].startswith(workers[0])  # complete in itself: it goes into a new chat


async def test_two_unreadable_replies_fail_the_task_clearly(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    d, workers, _ = await mission(env, monkeypatch, [plan_reply(["calc.py"])], [page_reply("other.py")])
    assert d["mission"]["status"] == "failed"
    assert d["tasks"][0]["error"]["code"] == "BAD_WORKER_OUTPUT" and "NOT_OWNED" in d["tasks"][0]["error"]["message"]
    assert len(workers) == 2 and d["pull_requests"] == []


async def test_a_plan_giving_one_file_to_two_parallel_tasks_is_refused(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    d, workers, planners = await mission(
        env, monkeypatch, [plan_reply(["calc.py"], ["calc.py"]), plan_reply(["calc.py"])], [page_reply()]
    )
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert len(planners) == 2 and "calc.py" in planners[1]
    assert "Files you own (write or delete no other): calc.py" in workers[0]


class Redrawing:
    """A chat page redraws what it already showed while it answers: the streamed pieces do not add up to the answer.
    Only the final text is the reply."""

    def __init__(self, inner: FuncConnection) -> None:
        self.inner = inner

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    async def stream(self, request: Any) -> Any:
        whole = await collect(self.inner.stream(request))
        yield GenerationChunk(text="Thinking about it… {")
        yield GenerationChunk(result=whole)


async def test_the_final_text_is_the_reply_not_the_streamed_pieces(env: Env) -> None:
    def reply(user: str, _system: str) -> str | None:
        head = user.splitlines()[0]
        if head == P.PLANNER:
            return plan_reply(["calc.py"])
        if head == P.WORKER:
            return json.dumps({"summary": "s", "files": [{"path": "calc.py", "content": "test_x = 1\n"}]})
        return json.dumps({"verdict": "approve", "summary": "ok", "comments": []})

    async def build(_s: Any, _row: Any) -> Redrawing:
        return Redrawing(FuncConnection(reply, 5))

    env.c.workforce.d.build_connection = build
    t = await make_team(env, coders=1, limits={"max_replans": 0, "retry_backoff_s": 0})
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    got = await env.api("GET", f"/missions/{m['id']}/files/calc.py")
    assert got.json()["content"] == "test_x = 1\n"


def test_blank_lines_the_page_swallowed_are_put_back() -> None:
    old = "import os\n\n\ndef a():\n    return 1\n\n\ndef b():\n    return 2\n"
    seen = "import os\n\ndef a():\n    return 10\n\ndef b():\n    return 2\n\ndef c():\n    return 3\n"
    assert restore_blank_lines(old, seen) == (
        "import os\n\n\ndef a():\n    return 10\n\n\ndef b():\n    return 2\n\ndef c():\n    return 3\n"
    )
    assert restore_blank_lines(old, "x = 1\n") == "x = 1\n"


async def test_a_json_answer_from_the_bridge_is_refused_with_a_clear_reason(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    legacy = json.dumps({"summary": "calc", "files": [{"path": "calc.py", "content": "x = 1\n"}]})
    d, workers, _ = await mission(env, monkeypatch, [plan_reply(["calc.py"])], [legacy])
    assert d["mission"]["status"] == "failed"
    err = d["tasks"][0]["error"]
    assert err["code"] == "BAD_WORKER_OUTPUT" and any(c in err["message"] for c in ("NO_WRAPPER", "NO_SUMMARY"))
    assert len(workers) == 2 and "<correction>" in workers[1]  # asked once more, then a clear failure
    assert d["pull_requests"] == []  # the JSON files never reached a pull request


async def test_a_page_worker_never_runs_a_step_session_even_if_steps_are_set(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    async def from_page(*_a: Any) -> bool:
        return True

    def reply(user: str, _system: str) -> str | None:
        head = user.splitlines()[0]
        calls.append(user)
        if head == P.PLANNER:
            return plan_reply(["calc.py"])
        if head == P.WORKER:
            return page_reply()
        if head == P.REVIEWER:
            return json.dumps({"verdict": "approve", "summary": "ok", "comments": []})
        return None

    async def build(_s: Any, _row: Any) -> FuncConnection:
        return FuncConnection(reply, 5)

    monkeypatch.setattr(TaskRunner, "_from_page", from_page)
    env.c.workforce.d.build_connection = build
    t = await make_team(env, coders=1, limits={"max_replans": 0, "retry_backoff_s": 0, "worker_steps": 4})
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    workers = [c for c in calls if c.startswith(P.WORKER)]
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert len(workers) == 1 and "<<<FILE" in workers[0] and "ACTION:" not in workers[0]


async def test_a_plan_with_a_damaged_path_is_sent_back_once_with_the_right_name(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    d, workers, planners = await mission(
        env,
        monkeypatch,
        [plan_reply(["pkg/init.py"]), plan_reply(["pkg/__init__.py"])],
        [page_reply("pkg/__init__.py")],
    )
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert len(planners) == 2 and "looks damaged" in planners[1] and "'pkg/__init__.py'" in planners[1]
    assert len(workers) == 1


async def test_a_plan_that_stays_damaged_fails_clearly_before_any_work(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    d, workers, _ = await mission(env, monkeypatch, [plan_reply(["pkg/init.py"])], [page_reply("pkg/init.py")])
    assert d["mission"]["status"] == "failed" and d["mission"]["error"]["code"] == "PLAN_INVALID"
    assert "looks damaged" in d["mission"]["error"]["message"] and workers == []
