"""A check may only be called PASS when it ran on the whole project. A snapshot that is too big, or holds a file that
cannot be read, is never cut down quietly: nothing runs and the result is INCOMPLETE. And what a worker checks while it
works in steps decides about the task exactly as a one-shot ``run`` list does."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from app.software_team.gitrepo import Repo
from app.workforce import verify
from app.workforce.verify import Command, CommandResult, Refused, SandboxVerifier

from .conftest import Env
from .team_helpers import events
from .test_d_worker_session import Script, act, go
from .test_m3_verification import BAD, GOOD, REF, UNITTEST, Checker, Model, answer
from .test_m3_verification import go as go_one_shot

CMD = Command("python3 t.py", ["python3", "t.py"])


class Untouchable:
    async def put_files(self, *_a: Any) -> None:
        raise AssertionError("an incomplete snapshot must never reach the sandbox")

    execute = put_files


@pytest.mark.parametrize(
    "files",
    [
        [(f"f{i}.py", "") for i in range(verify.MAX_FILES + 1)],
        [("big.bin", b"x" * verify.MAX_BYTES), ("t.py", "print(1)")],
    ],
    ids=["too many files", "too many bytes"],
)
async def test_an_oversized_project_is_incomplete_and_nothing_runs(files: verify.Files) -> None:
    with pytest.raises(verify.IncompleteSnapshot):
        verify.pack_files(files)
    results = await SandboxVerifier(Untouchable()).run(REF, "verify/t1-a1", files, [CMD])  # type: ignore[arg-type]
    assert [(r.ran, r.passed, r.incomplete) for r in results] == [(False, False, True)]
    assert verify.verdict(results) == "incomplete"
    text = verify.render(results)
    assert "INCOMPLETE - this is NOT a pass" in text and "PASS." not in text and "exit 0" not in text


def test_exactly_at_the_limits_is_still_whole() -> None:
    verify.pack_files([(f"f{i}.py", "") for i in range(verify.MAX_FILES)])
    verify.pack_files([("big.bin", b"x" * verify.MAX_BYTES)])


def test_only_a_complete_successful_run_of_everything_asked_is_a_pass() -> None:
    ok = CommandResult("a", True, 0)
    assert verify.verdict([ok]) == "pass"
    assert verify.verdict([ok, CommandResult("b", True, 1)]) == "fail"
    assert verify.verdict([ok, CommandResult("b", False, reason="sandbox died")]) == "incomplete"
    assert verify.verdict([ok], [Refused("rm", "no")]) == "incomplete"
    assert verify.verdict([CommandResult("a", False, reason="no docker")]) == "not_run"
    assert verify.verdict([]) == "not_run"


async def test_the_snapshot_keeps_every_byte_and_names_what_it_cannot_read(tmp_path: Path) -> None:
    repo = Repo(tmp_path / "repo")
    await repo.init("hi\n")
    (repo.path / "data.bin").write_bytes(b"\x00\xff")
    (repo.path / "has space.py").write_text("x = 1\n")
    await repo.git(["add", "-A"])
    await repo.git(["commit", "-q", "-m", "more"])
    files, missing = await verify.snapshot(repo, "main", {"new.py": "y = 2\n"})
    assert dict(files) == {"README.md": b"hi\n", "data.bin": b"\x00\xff", "new.py": "y = 2\n"}
    assert missing == ["has space.py"]
    stopped = verify.not_checked([CMD], files, missing)
    assert verify.verdict(stopped) == "incomplete" and "has space.py" in stopped[0].reason


async def test_a_mission_on_a_project_too_big_to_check_is_stopped_as_incomplete(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(verify, "MAX_FILES", 1)  # README.md and calc.py are already too many
    model, chk = Model(answer(GOOD, [UNITTEST])), Checker()
    d = await go_one_shot(env, model, chk)
    assert d["mission"]["status"] != "completed" and chk.calls == []
    assert d["pull_requests"] == [] and model.reviews == []
    assert d["tasks"][0]["error"]["code"] == "CHECKS_INCOMPLETE"


async def test_in_steps_an_incomplete_check_is_recorded_as_incomplete(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(verify, "MAX_FILES", 1)
    script = Script([act("write", path="calc.py", content=GOOD), act("run", commands=[UNITTEST]), "FINAL: ok"])
    d = await go(env, script, Checker())
    done = [e for e in await events(env, d["mission"]["run_id"]) if e["event_type"] == "tool.execution.completed"]
    assert done[-1]["payload"]["output"]["status"] == "incomplete"
    assert "INCOMPLETE - this is NOT a pass" in script.prompts[2]  # the worker was told while it worked
    assert d["pull_requests"] == [] and script.reviews == []
    assert d["tasks"][0]["error"]["code"] == "CHECKS_INCOMPLETE"


async def test_a_worker_cannot_ship_past_its_own_failing_check(env: Env) -> None:
    script = Script(
        [
            act("write", path="calc.py", content=BAD),
            act("run", commands=[UNITTEST]),
            "FINAL: all good (it is not)",
            act("write", path="calc.py", content=GOOD),
            act("run", commands=[UNITTEST]),
            "FINAL: fixed",
        ]
    )
    d = await go(env, script, Checker())
    assert d["mission"]["status"] == "completed" and d["tasks"][0]["attempts"] == 2
    assert [p["status"] for p in d["pull_requests"]] == ["merged"]  # the failing attempt never became a pull request
    assert "AssertionError" in script.prompts[3]  # the real output came back to the worker
    assert "Overall check result: PASS." in script.reviews[0]


async def test_a_write_after_the_last_run_is_checked_too(env: Env) -> None:
    script = Script(
        [
            act("write", path="calc.py", content=GOOD),
            act("run", commands=[UNITTEST]),
            act("write", path="calc.py", content=BAD),
            "FINAL: ok",
            act("write", path="calc.py", content=GOOD),
            "FINAL: fixed",
        ]
    )
    chk = Checker()
    d = await go(env, script, chk)
    assert d["tasks"][0]["attempts"] == 2
    assert [p["status"] for p in d["pull_requests"]] == ["merged"]


async def test_other_commands_cannot_push_a_failing_check_out_of_the_final_run(env: Env) -> None:
    others = [f"python3 -c 'print({i})'" for i in range(verify.MAX_COMMANDS)]

    class FailsOne(Checker):
        async def run(self, _ref: Any, workdir: str, files: Any, commands: list[Command]) -> list[CommandResult]:
            self.calls.append((workdir, files, [c.text for c in commands]))
            return [CommandResult(c.text, True, 1 if c.text == UNITTEST else 0, "out") for c in commands]

    script = Script(
        [
            act("write", path="calc.py", content=GOOD),
            act("run", commands=[UNITTEST]),
            act("run", commands=others),
            "FINAL: ok",
        ]
    )
    chk = FailsOne()
    d = await go(env, script, chk, limits={"limits": {"worker_steps": 12, "max_retries": 0}})
    assert chk.calls[2][2][0] == UNITTEST and len(chk.calls[2][2]) == verify.MAX_COMMANDS
    assert d["pull_requests"] == [] and d["mission"]["status"] != "completed"


async def test_more_failing_checks_than_may_run_are_all_kept_and_the_change_is_stopped(env: Env) -> None:
    failing = [f"python3 -c 'raise SystemExit({i})'" for i in range(1, verify.MAX_COMMANDS + 2)]

    class AllFail(Checker):
        async def run(self, _ref: Any, workdir: str, files: Any, commands: list[Command]) -> list[CommandResult]:
            self.calls.append((workdir, files, [c.text for c in commands]))
            return [CommandResult(c.text, True, 1, "out") for c in commands]

    script = Script(
        [
            act("write", path="calc.py", content=GOOD),
            act("run", commands=failing[:3]),
            act("run", commands=failing[3:]),
            "FINAL: ok",
        ]
    )
    d = await go(env, script, AllFail(), limits={"limits": {"worker_steps": 12, "max_retries": 0}})
    assert d["pull_requests"] == [] and d["mission"]["status"] != "completed"
    assert d["tasks"][0]["error"]["code"] in ("CHECKS_FAILED", "CHECK_REFUSED")
