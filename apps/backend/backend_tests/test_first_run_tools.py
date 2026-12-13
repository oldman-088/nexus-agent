"""The owner's tools for the first real run: the readiness check and the seeding of a mission (MOCK models only).

The readiness check must say what is missing, must not reach a provider and must never print the key. The seeding
must put the trial files into a mission before its plan is approved, and nowhere else.
"""

from __future__ import annotations

import importlib.util
import io
import json
import socket
import subprocess
import sys
import zipfile
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from app.workforce import prompts as P

from .conftest import Env
from .team_helpers import drive
from .test_formation import make_org, use_func
from .test_sandbox import needs_docker

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
KEY = "not-a-real-key-7f3a9c"  # only has to be stored and never shown


def script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


check = script("first_run_check")
seeding = script("seed_trial_mission")

PRICING = "def total(cents):\n    return cents\n"
PRICING_NEW = "def total(cents):\n    if cents < 0:\n        raise ValueError\n    return cents\n"
TESTS = "from pricing import total\n\n\ndef test_total():\n    assert total(5) == 5\n"


def docker_ok(args: list[str]) -> tuple[int, str]:
    return 0, "29.1.3" if args[0] == "version" else "pytest 9.2.0"


def source_repo(tmp_path: Path) -> Path:
    src = tmp_path / "shop"
    src.mkdir()
    (src / "pricing.py").write_text(PRICING)
    (src / "test_pricing.py").write_text(TESTS)
    (src / "untracked.txt").write_text("private")
    (src / ".gitignore").write_text("__pycache__/\n")  # tracked, as in a real repository: left behind, not refused
    for args in (["init", "-q"], ["add", ".gitignore", "pricing.py", "test_pricing.py"]):
        subprocess.run(["git", "-C", str(src), *args], check=True)  # noqa: S603, S607
    return src


# ---------------------------------------------------------------- readiness
def statuses(results: list[Any]) -> dict[str, str]:
    return {r.what: r.status for r in results}


async def test_an_empty_installation_is_reported_as_not_ready_with_what_is_missing(env: Env) -> None:
    got = statuses(check.check_database(env.state_dir, 8))
    assert got["اتصالات API مسموحة"] == "FAIL" and got["المفتاح موجود"] == "FAIL", got


async def test_a_prepared_installation_passes_and_the_key_is_never_shown(
    env: Env, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (await env.api("PUT", "/connections/settings/api", json={"enabled": True})).status_code == 200
    r = await env.api(
        "POST",
        "/connections",
        json={
            "kind": "api",
            "name": "Claude",
            "api_key": KEY,
            "config": {"provider": "anthropic", "model": "claude-sonnet-5-5"},
        },
    )
    assert r.status_code == 201, r.text
    conn = r.json()["id"]
    members = [
        {"agent_id": (await env.make_agent(name=role, connection_id=conn))["id"], "role": role, "capabilities": []}
        for role in ("manager", "reviewer", "coder")
    ]
    team = {"name": "Trial", "pattern": "hierarchical", "limits": {"worker_steps": 8}, "members": members}
    r = await env.api("POST", "/teams", json=team)
    assert r.status_code == 201, r.text
    await env.api("PUT", "/quality-settings", json={"required_checks": ["python3 -m pytest -q"]})

    real_connect = socket.create_connection

    def local_only(address: tuple[str, int], *a: Any, **kw: Any) -> Any:
        assert address[0] == "127.0.0.1", f"the check tried to reach {address}"
        return real_connect(address, *a, **kw)

    monkeypatch.setattr(socket, "create_connection", local_only)
    with socket.socket() as listener:  # stands for the running backend
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = str(listener.getsockname()[1])
        code = check.main(["--state-dir", str(env.state_dir), "--port", port], docker=docker_ok)
    out = capsys.readouterr().out
    assert code == 0 and "[FAIL]" not in out and "[WARN]" not in out, out
    assert KEY not in out

    # the one setting the owner is likely to forget
    failed = [r for r in check.check_database(env.state_dir, 12) if r.status == "FAIL"]
    assert any("worker_steps = 8" in r.detail for r in failed), failed


def test_the_real_database_folder_is_never_accepted() -> None:
    got = check.check_database(check.REAL_STATE, 8)
    assert [r.status for r in got] == ["FAIL"]


def test_no_docker_is_a_failure_not_a_skip() -> None:
    assert [r.status for r in check.check_docker(lambda _args: (1, "no daemon"))] == ["FAIL"]


# ---------------------------------------------------------------- seeding
async def test_seeding_refuses_the_real_folder_and_a_missing_mission(env: Env, tmp_path: Path) -> None:
    src = source_repo(tmp_path)
    with pytest.raises(seeding.SeedError):
        await seeding.seed(src, seeding.REAL_STATE)
    with pytest.raises(seeding.SeedError):  # nothing is waiting for approval
        await seeding.seed(src, env.state_dir)


def test_seeding_refuses_a_link_that_leaves_the_repository(tmp_path: Path) -> None:
    src = source_repo(tmp_path)
    (src / "link.py").symlink_to("/etc/hostname")
    subprocess.run(["git", "-C", str(src), "add", "link.py"], check=True)  # noqa: S603, S607
    with pytest.raises(seeding.SeedError):
        seeding.tracked_files(src)


@needs_docker
async def test_a_seeded_mission_works_on_the_files_and_its_tests_gate_it(env: Env, tmp_path: Path) -> None:
    org = await make_org(env)
    body = (await env.api("GET", f"/teams/{org['team']['id']}")).json()
    members = [{k: m[k] for k in ("agent_id", "role", "capabilities")} for m in body["members"]]
    team = {"name": "All hands", "pattern": "hierarchical", "limits": {}, "members": members}
    await env.api("PUT", f"/teams/{org['team']['id']}", json=team)
    await env.api("PUT", "/quality-settings", json={"required_checks": ["python3 -m pytest -q"]})
    seen: list[str] = []

    def model(user: str, system: str) -> str | None:
        head = user.splitlines()[0]
        if head == P.PLANNER:
            task = {"id": "t1", "title": "Guard total", "description": "change pricing.py", "role": "backend"}
            return json.dumps({"tasks": [{**task, "depends_on": []}]})
        if head == P.WORKER:
            seen.append(user)
            return json.dumps({"summary": "guarded", "files": [{"path": "pricing.py", "content": PRICING_NEW}]})
        if head == P.REVIEWER:
            return json.dumps({"verdict": "approve", "summary": "ok", "comments": []})
        return None

    use_func(env, model)
    r = await env.api(
        "POST", "/missions", json={"team_id": org["team"]["id"], "title": "t", "objective": "Fix pricing.py"}
    )
    assert r.status_code == 201, r.text
    mid = r.json()["id"] if "id" in r.json() else r.json()["mission"]["id"]
    await drive(env, mid, approve_plan=False, until=("awaiting_plan_approval", "failed"))

    seeded, names = await seeding.seed(source_repo(tmp_path), env.state_dir, mid)
    assert seeded == mid and names == ["pricing.py", "test_pricing.py"]

    d = await drive(env, mid, wait_s=240)
    assert d["mission"]["status"] == "completed", (d["mission"]["error"], [t["error"] for t in d["tasks"]])
    assert "return cents" in seen[0]  # the worker was shown the seeded file
    got = zipfile.ZipFile(io.BytesIO((await env.api("GET", f"/missions/{mid}/files.zip")).content))
    assert got.read("pricing.py").decode() == PRICING_NEW and got.read("test_pricing.py").decode() == TESTS
    assert "untracked.txt" not in got.namelist()
