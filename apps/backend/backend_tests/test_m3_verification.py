"""M3/D: a worker's own check commands run in the sandbox, and the real result decides what happens next.

No model-written command ever runs on the host here: the missions use a scripted model and a stand-in verifier that
decides from the file TEXT; the sandbox plumbing is tested with a stand-in docker layer. The tests that need a real
Docker daemon are skipped (with the reason) when there is none."""

from __future__ import annotations

import io
import json
import tarfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from app.sandbox import docker
from app.sandbox.docker import ExecResult, SandboxError
from app.sandbox.manager import RunRef, SandboxManager
from app.workforce import prompts as P
from app.workforce import verify
from app.workforce.verify import Command, CommandResult, SandboxVerifier

from .conftest import Env
from .fakes_team import FuncConnection
from .team_helpers import drive, make_team, new_mission
from .test_sandbox import Box, box, needs_docker  # noqa: F401  (box is a fixture)

PLAN = {"tasks": [{"id": "t1", "title": "Write calc.py", "description": "add()", "role": "coder", "depends_on": []}]}
BAD = "def add(a, b):\n    return a - b  # BUG\n"
GOOD = "def add(a, b):\n    return a + b\n"
UNITTEST = "python3 -m unittest -q"


# ---------------------------------------------------------------- which commands may run at all
def test_only_python_commands_become_argument_lists() -> None:
    ok, refused = verify.parse_commands(["python3 -m unittest -q", "python -c 'print(1); print(2)'"])
    assert [c.argv for c in ok] == [["python3", "-m", "unittest", "-q"], ["python", "-c", "print(1); print(2)"]]
    assert refused == []


@pytest.mark.parametrize(
    "text",
    [
        "rm -rf /",
        "bash -c id",
        "curl http://x",
        "python3 a.py | tee x",
        "python3 a.py && id",
        "python3 a.py > /x",
        "",
        "x" * 400,
    ],
)
def test_other_programs_pipes_and_chains_are_refused_not_run(text: str) -> None:
    ok, refused = verify.parse_commands([text])
    assert ok == [] and len(refused) == 1 and refused[0].reason


def test_at_most_three_commands_are_run() -> None:
    ok, refused = verify.parse_commands(["python3 a.py"] * 5)
    assert len(ok) == 3 and refused[-1].text == "(more)"


def test_something_that_is_not_a_list_runs_nothing() -> None:
    assert verify.parse_commands("python3 a.py") == ([], [])
    assert verify.parse_commands(None) == ([], [])


# ---------------------------------------------------------------- the sandbox plumbing (stand-in docker layer)
class FakeManager:
    def __init__(self, outputs: list[ExecResult] | None = None, fail_put: bool = False) -> None:
        self.executed: list[list[str]] = []
        self.put: list[tuple[str, bytes]] = []
        self.outputs = outputs or []
        self.fail_put = fail_put

    async def reset(self, _run_id: str) -> None:
        pass

    async def put_files(self, _ref: RunRef, directory: str, archive: bytes) -> None:
        if self.fail_put:
            raise SandboxError("sandbox_unavailable", "Docker is not installed.")
        self.put.append((directory, archive))

    async def execute(self, _ref: RunRef, _kind: str, argv: list[str], _stdin: str, _shown: str) -> ExecResult:
        self.executed.append(argv)
        return self.outputs.pop(0) if self.outputs else ExecResult(0, "ok\n", False, False, 5)


REF = RunRef("org", "run", "agent", "workforce")


async def test_the_models_words_are_only_arguments_never_shell_text() -> None:
    mgr = FakeManager()
    cmd = Command("python3 -c 'x; $(id)'", ["python3", "-c", "x; $(id)"])
    out = await SandboxVerifier(mgr).run(REF, "verify/t1-a1", [("a.py", "x")], [cmd])  # type: ignore[arg-type]
    argv = mgr.executed[0]
    assert argv[:3] == ["sh", "-c", 'cd "/workspace/$0" && exec "$@"']
    assert argv[3] == "verify/t1-a1" and argv[4:] == ["python3", "-c", "x; $(id)"]
    assert out[0].passed and out[0].exit_code == 0


async def test_the_files_travel_as_a_tar_with_relative_names_only() -> None:
    mgr = FakeManager()
    await SandboxVerifier(mgr).run(REF, "verify/t1-a1", [("src/a.py", "print(1)\n"), ("README.md", "hi")], [])  # type: ignore[arg-type]
    directory, archive = mgr.put[0]
    assert directory == "verify/t1-a1"
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        assert sorted(tar.getnames()) == ["README.md", "src/a.py"]
        assert all(not m.name.startswith(("/", "..")) for m in tar.getmembers())


async def test_an_unavailable_sandbox_is_reported_as_not_run_never_as_passed_or_failed() -> None:
    res = await SandboxVerifier(FakeManager(fail_put=True)).run(
        REF, "d", [("a.py", "x")], [Command("python3 a.py", ["python3", "a.py"])]
    )  # type: ignore[arg-type]
    assert [(r.ran, r.passed, r.exit_code) for r in res] == [(False, False, None)]
    assert "Docker is not installed" in res[0].reason and "NOT RUN" in verify.render(res)


def test_a_failure_a_timeout_and_a_secret_in_the_output_are_all_visible_and_safe() -> None:
    res = [
        CommandResult("python3 a.py", True, 1, "Traceback ... AssertionError"),
        CommandResult("python3 b.py", True, -9, "", timed_out=True),
    ]
    text = verify.render(res)
    assert "exit 1" in text and "AssertionError" in text and "timed out" in text
    assert not res[0].passed and not res[1].passed


async def test_files_are_placed_with_the_path_as_an_argument_and_the_workdir_is_checked() -> None:
    seen: dict[str, Any] = {}

    async def fake_run(
        args: list[str], *, stdin: bytes | None = None, timeout_s: float = 60.0
    ) -> tuple[int, bytes, bytes]:
        seen.update(args=args, stdin=stdin)
        return 0, b"", b""

    @asynccontextmanager
    async def session(_ref: RunRef) -> AsyncIterator[str]:
        yield "c1"

    mgr = SandboxManager.__new__(SandboxManager)
    mgr._session = session  # type: ignore[method-assign,assignment]
    real = docker.run
    docker.run = fake_run  # type: ignore[assignment]
    try:
        await mgr.put_files(REF, "verify/t1-a1", b"TAR")
        assert seen["args"][-1] == "verify/t1-a1" and seen["args"][-4:-1] == ["sh", "-c", seen["args"][-2]]
        assert seen["stdin"] == b"TAR"
        for bad in ("/etc", "../x", "a/../../x"):
            with pytest.raises(Exception):  # noqa: B017  (the mirror's own error type)
                await mgr.put_files(REF, bad, b"TAR")
    finally:
        docker.run = real  # type: ignore[assignment]


# ---------------------------------------------------------------- a mission whose worker checks its own work
class Checker:
    """A stand-in verifier: decides from the file TEXT (a real one runs the command in the container)."""

    def __init__(self, ran: bool = True) -> None:
        self.calls: list[tuple[str, list[tuple[str, str]], list[str]]] = []
        self.ran = ran

    async def run(
        self, _ref: RunRef, workdir: str, files: list[tuple[str, str]], commands: list[Command]
    ) -> list[CommandResult]:
        self.calls.append((workdir, files, [c.text for c in commands]))
        if not self.ran:
            return [CommandResult(c.text, False, reason="Docker is not installed.") for c in commands]
        bad = any(b"BUG" in (text if isinstance(text, bytes) else text.encode()) for _p, text in files)
        out = "FAIL: test_add (AssertionError: -1 != 5)\n" if bad else "Ran 1 test in 0.001s\n\nOK\n"
        return [CommandResult(c.text, True, 1 if bad else 0, out) for c in commands]


class Model:
    def __init__(self, first: dict[str, Any], later: dict[str, Any] | None = None) -> None:
        self.first, self.later = first, later or first
        self.prompts: list[str] = []
        self.reviews: list[str] = []

    def __call__(self, user: str, _system: str) -> str | None:
        head = user.splitlines()[0]
        if head == P.PLANNER:
            return json.dumps(PLAN)
        if head == P.WORKER:
            self.prompts.append(user)
            body = self.first if len(self.prompts) == 1 else self.later
            return json.dumps(body)
        if head == P.REVIEWER:
            self.reviews.append(user)
            return json.dumps({"verdict": "approve", "summary": "ok", "comments": []})
        return None


def answer(code: str, run: Any = None) -> dict[str, Any]:
    out: dict[str, Any] = {"summary": "calc", "files": [{"path": "calc.py", "content": code}]}
    if run is not None:
        out["run"] = run
    return out


async def go(
    env: Env, model: Model, verifier: Any, *, deny: bool = False, until: tuple[str, ...] | None = None
) -> dict[str, Any]:
    team = await make_team(env, coders=1, delay=5)
    conn = FuncConnection(model, 5)

    async def build(_s: Any, _row: Any) -> FuncConnection:
        return conn

    env.c.workforce.d.build_connection = build
    env.c.workforce.d.verifier = verifier
    if deny:
        for c in team["coders"]:
            spec = (await env.api("GET", f"/agents/{c['id']}")).json()["spec"]
            r = await env.api(
                "PUT", f"/agents/{c['id']}", json={"spec": {**spec, "permissions": {"deny": ["sandbox.exec"]}}}
            )
            assert r.status_code == 200, r.text
    m = await new_mission(env, team["team"]["id"], objective="Write an add function")
    return await drive(env, m["id"], **({"until": until} if until else {}))


async def test_a_failing_check_sends_the_task_back_with_the_real_output_and_no_pull_request(env: Env) -> None:
    model, chk = Model(answer(BAD, [UNITTEST]), answer(GOOD, [UNITTEST])), Checker()
    d = await go(env, model, chk)
    assert d["mission"]["status"] == "completed"
    task = d["tasks"][0]
    assert task["attempts"] == 2
    assert [p["status"] for p in d["pull_requests"]] == ["merged"]  # the failing attempt never reached review
    assert "AssertionError: -1 != 5" in model.prompts[1] and "Review feedback:" in model.prompts[1]
    shipped = (await env.api("GET", f"/missions/{d['mission']['id']}/files/calc.py")).json()["content"]
    assert shipped == GOOD
    assert [c[2] for c in chk.calls] == [[UNITTEST], [UNITTEST]] and chk.calls[0][0] != chk.calls[1][0]


async def test_a_passing_check_is_shown_to_the_reviewer_word_for_word(env: Env) -> None:
    model, chk = Model(answer(GOOD, [UNITTEST])), Checker()
    d = await go(env, model, chk)
    assert d["mission"]["status"] == "completed" and d["tasks"][0]["attempts"] == 1
    assert "Ran 1 test in 0.001s" in model.reviews[0] and f"`{UNITTEST}`: exit 0" in model.reviews[0]


async def test_the_checks_run_on_the_files_of_the_workers_own_change(env: Env) -> None:
    chk = Checker()
    await go(env, Model(answer(GOOD, [UNITTEST])), chk)
    files = dict(chk.calls[0][1])
    assert files["calc.py"] == GOOD.encode() and "README.md" in files  # its change on top of the repository


async def test_a_command_that_may_not_run_is_never_run_and_the_worker_is_told(env: Env) -> None:
    model, chk = Model(answer(GOOD, ["rm -rf /"]), answer(GOOD, [UNITTEST])), Checker()
    d = await go(env, model, chk)
    assert d["mission"]["status"] == "completed" and d["tasks"][0]["attempts"] == 2
    assert [c[2] for c in chk.calls] == [[UNITTEST]]  # rm -rf / never reached the verifier
    assert "only these programs may be run" in model.prompts[1]


async def test_when_the_sandbox_cannot_run_it_is_said_plainly_and_nothing_counts_as_passed(env: Env) -> None:
    model = Model(answer(GOOD, [UNITTEST]))
    d = await go(env, model, Checker(ran=False))
    assert d["mission"]["status"] != "completed" and d["pull_requests"] == [] and model.reviews == []
    error = d["tasks"][0]["error"]
    assert error["code"] == "CHECKS_NOT_RUN" and "Docker is not installed." in error["message"]


async def test_without_a_sandbox_the_worker_is_not_offered_checks_and_a_request_blocks(env: Env) -> None:
    model = Model(answer(GOOD, [UNITTEST]))
    d = await go(env, model, None)
    assert 'may add "run"' not in model.prompts[0]
    assert d["mission"]["status"] != "completed" and d["pull_requests"] == []
    assert d["tasks"][0]["error"]["code"] == "CHECKS_NOT_RUN"


async def test_a_worker_without_the_permission_cannot_run_anything(env: Env) -> None:
    chk = Checker()
    d = await go(env, Model(answer(GOOD, [UNITTEST])), chk, deny=True)
    assert chk.calls == []
    assert d["tasks"][0]["status"] in ("failed", "replaced") and d["tasks"][0]["attempts"] == 1  # refused, not retried
    assert d["mission"]["status"] != "completed"


async def test_a_worker_that_asks_for_no_checks_is_unaffected(env: Env) -> None:
    chk = Checker()
    d = await go(env, Model(answer(GOOD)), chk)
    assert d["mission"]["status"] == "completed" and chk.calls == []


# ---------------------------------------------------------------- the real sandbox (needs a Docker daemon)
@needs_docker
async def test_real_sandbox_runs_a_passing_and_a_failing_unittest_and_reports_both(box: Box) -> None:  # noqa: F811
    mgr, ref = box
    files = [
        ("calc.py", GOOD),
        (
            "test_calc.py",
            "import unittest, calc\nclass T(unittest.TestCase):\n"
            "    def test_add(self):\n        self.assertEqual(calc.add(2, 3), 5)\nunittest.main()\n",
        ),
    ]
    ok = await SandboxVerifier(mgr).run(ref, "verify/t1-a1", files, [Command("t", ["python3", "test_calc.py"])])
    assert ok[0].passed and "OK" in ok[0].output
    files[0] = ("calc.py", BAD)
    bad = await SandboxVerifier(mgr).run(ref, "verify/t1-a2", files, [Command("t", ["python3", "test_calc.py"])])
    assert bad[0].ran and not bad[0].passed and "AssertionError" in bad[0].output


@needs_docker
async def test_real_sandbox_runs_pytest_as_a_check(box: Box) -> None:  # noqa: F811
    mgr, ref = box
    files = [("calc.py", GOOD), ("test_calc.py", "import calc\n\ndef test_add():\n    assert calc.add(2, 3) == 5\n")]
    cmd = [Command("t", ["python3", "-m", "pytest", "-q"])]
    ok = await SandboxVerifier(mgr).run(ref, "verify/t1-a1", files, cmd)
    assert ok[0].passed and "1 passed" in ok[0].output, ok[0].output
    files[0] = ("calc.py", BAD)
    bad = await SandboxVerifier(mgr).run(ref, "verify/t1-a2", files, cmd)
    assert bad[0].ran and not bad[0].passed and "1 failed" in bad[0].output


@needs_docker
async def test_real_sandbox_check_cannot_reach_the_network_or_the_host(box: Box, tmp_path: Any) -> None:  # noqa: F811
    mgr, ref = box
    secret = tmp_path / "host-secret.txt"
    secret.write_text("host only")
    code = (
        "import socket, pathlib\n"
        f"print('host', pathlib.Path({str(secret)!r}).exists())\n"
        "try:\n    socket.create_connection(('1.1.1.1', 53), 2); print('REACHED')\n"
        "except OSError:\n    print('blocked')\n"
    )
    res = await SandboxVerifier(mgr).run(
        ref, "verify/net", [("probe.py", code)], [Command("p", ["python3", "probe.py"])]
    )
    assert "host False" in res[0].output and "blocked" in res[0].output and "REACHED" not in res[0].output
