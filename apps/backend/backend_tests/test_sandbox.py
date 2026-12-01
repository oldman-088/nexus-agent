"""The sandbox: what it can do and, above all, what it cannot. Needs Docker (skipped with the reason otherwise)."""

from __future__ import annotations

import asyncio
import io
import shutil
import subprocess
import tarfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from app.sandbox import docker, mirror
from app.sandbox.docker import Limits
from app.sandbox.manager import RunRef, SandboxManager

from .conftest import Env, add_user

_INFO = ["docker", "info"]
HAS_DOCKER = shutil.which(_INFO[0]) is not None and subprocess.run(_INFO, capture_output=True).returncode == 0  # noqa: S603
needs_docker = pytest.mark.skipif(not HAS_DOCKER, reason="Docker is not available: the sandbox cannot be tested")


# ---------------------------------------------------------------- the host side (no Docker needed)
@pytest.mark.parametrize("bad", ["/etc/passwd", "../x", "a/../../x", "", "a\\b", "a\0b"])
def test_paths_outside_the_workspace_are_refused(bad: str) -> None:
    with pytest.raises(mirror.MirrorError):
        mirror.safe_relative(bad)


def _tar(members: list[tuple[str, bytes, str]]) -> io.BytesIO:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, data, kind in members:
            info = tarfile.TarInfo(name)
            if kind == "link":
                info.type, info.linkname = tarfile.SYMTYPE, data.decode()
                tar.addfile(info)
            else:
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
    out.seek(0)
    return out


def test_links_from_the_sandbox_are_dropped(tmp_path: Path) -> None:
    archive = _tar([("ok.txt", b"hi", "file"), ("leak", b"/etc/passwd", "link")])
    assert mirror.unpack(archive, tmp_path / "w") == 1
    assert [p.name for p in (tmp_path / "w").iterdir()] == ["ok.txt"]


def test_an_archive_that_escapes_is_rejected_and_the_old_copy_kept(tmp_path: Path) -> None:
    mirror.unpack(_tar([("keep.txt", b"1", "file")]), tmp_path / "w")
    with pytest.raises(mirror.MirrorError):
        mirror.unpack(_tar([("../evil.txt", b"x", "file")]), tmp_path / "w")
    assert not (tmp_path / "evil.txt").exists() and (tmp_path / "w" / "keep.txt").read_text() == "1"


def test_every_restriction_is_on_the_command_line() -> None:
    args = docker.run_args("n", "l", "img", Limits())
    text = " ".join(args)
    for needle in (
        "--network none",
        "--read-only",
        "--cap-drop ALL",
        "no-new-privileges",
        "--pids-limit 128",
        "--memory 512m",
        "--memory-swap 512m",
        "--user 10001:10001",
    ):
        assert needle in text
    assert not {"--volume", "-v", "--mount", "--privileged"} & set(args)


# ---------------------------------------------------------------- the real sandbox
@pytest.fixture
async def box(env: Env) -> AsyncIterator[tuple[SandboxManager, RunRef]]:
    conn = (
        await env.api("POST", "/connections", json={"kind": "custom", "name": "D", "config": {"engine": "demo"}})
    ).json()
    agent = await env.make_agent(connection_id=conn["id"])
    _conv, run_id = await env.chat(agent["id"], "x")
    await env.wait_run(run_id)
    org = (await env.api("GET", "/auth/me")).json()["organization"]["id"]
    manager = env.c.sandbox
    manager.limits = Limits(memory="256m", pids=64, workspace_mb=32, exec_timeout_s=8, output_chars=20_000)
    yield manager, RunRef(org, run_id, agent["id"])
    await manager.release(run_id)


Box = tuple[SandboxManager, RunRef]


async def py(box: Box, code: str) -> Any:
    return await box[0].execute(box[1], "python", ["python3", "-u", "-"], code, code)


async def sh(box: Box, command: str) -> Any:
    return await box[0].execute(box[1], "shell", ["bash", "-s"], command, command)


@needs_docker
async def test_python_runs_and_files_persist_across_containers(box: Box) -> None:
    r = await py(box, "open('a.txt','w').write('kept'); print(6*7)")
    assert (r.exit_code, r.output.strip()) == (0, "42")
    await box[0].release(box[1].run_id)  # the container is gone
    assert (await sh(box, "cat a.txt; echo; git log --oneline | wc -l")).output.split() == ["kept", "1"]


@needs_docker
async def test_host_files_are_not_reachable(box: Box, tmp_path: Path) -> None:
    secret = tmp_path / "host-secret.txt"
    secret.write_text("host only")
    r = await sh(
        box,
        f"cat {secret} 2>&1; ls /var/run/docker.sock 2>&1; touch /etc/x 2>&1; "
        "id -u; grep CapEff /proc/self/status; env",
    )
    assert "host only" not in r.output
    assert "docker.sock': No such file" in r.output and "Read-only file system" in r.output
    assert "10001" in r.output and "CapEff:\t0000000000000000" in r.output
    assert not any(k in r.output for k in ("NEXUS_", "ANTHROPIC", "SSH_AUTH_SOCK"))


@needs_docker
async def test_network_is_off(box: Box) -> None:
    r = await py(
        box,
        "import socket\n"
        "for target in (('1.1.1.1', 53), ('172.17.0.1', 80), ('example.com', 80)):\n"
        "    try:\n        socket.create_connection(target, 2); print('REACHED', target)\n"
        "    except OSError as e:\n        print('blocked', type(e).__name__)\n"
        "print(sorted(n for _i, n in socket.if_nameindex()))\n",
    )
    assert r.output.count("blocked") == 3 and "REACHED" not in r.output and "['lo']" in r.output


@needs_docker
async def test_a_fork_bomb_is_contained_and_the_next_command_works(box: Box) -> None:
    r = await sh(box, "bomb(){ bomb|bomb& }; bomb; sleep 3; echo survived")
    assert r.duration_ms < 30_000
    after = await sh(box, "echo alive; ls /proc | grep -c '^[0-9]'")
    assert after.exit_code == 0 and "alive" in after.output
    assert int(after.output.split()[-1]) < 10  # nothing of the bomb is left


@needs_docker
async def test_time_memory_disk_and_output_limits(box: Box) -> None:
    slow = await sh(box, "sleep 60")
    assert slow.timed_out and slow.duration_ms < 25_000
    memory = await py(box, "x = bytearray(600*1024*1024); print('allocated')")
    assert memory.exit_code != 0 and "allocated" not in memory.output
    disk = await sh(box, "head -c 100M /dev/zero > big.bin; echo exit=$?; rm -f big.bin")
    assert "No space left" in disk.output
    noisy = await py(box, "print('x'*100000)")
    assert noisy.truncated and len(noisy.output) == 20_000


@needs_docker
async def test_background_processes_do_not_outlive_the_command_and_links_stay_inside(box: Box) -> None:
    await sh(box, "(sleep 30; echo late > late.txt) >/dev/null 2>&1 & ln -s /etc/passwd leak; echo ok > ok.txt")
    assert [f["path"] for f in box[0].listing(box[1].run_id)] == ["ok.txt"]
    processes = (await sh(box, "cat /proc/[0-9]*/cmdline | tr '\\0' ' '")).output
    assert "sleep 30" not in processes


@needs_docker
async def test_cancel_kills_the_running_command(box: Box) -> None:
    task = asyncio.create_task(sh(box, "sleep 7"))
    await asyncio.sleep(3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert box[1].run_id not in box[0]._containers
    code, out, _ = await docker.run(["ps", "-aq", "--filter", f"label=nexus.sandbox={box[0].label}"])
    assert code == 0 and not out.strip()


@needs_docker
async def test_agent_writes_runs_and_publishes_an_artifact(env: Env) -> None:
    conn = (
        await env.api(
            "POST", "/connections", json={"kind": "custom", "name": "Demo", "config": {"engine": "demo", "delay_ms": 0}}
        )
    ).json()
    tools = ["python_exec", "shell", "file_write", "artifact_save", "git_commit", "todo_update"]
    agent = await env.make_agent(
        connection_id=conn["id"], tools=tools, limits={"max_steps": 10, "max_tool_calls": 10, "timeout_s": 600}
    )
    _conv, run_id = await env.chat(agent["id"], "Please analyse the numbers [sandbox]")
    try:
        done = await env.wait_run(run_id, wait_s=120)
    finally:
        for e in await env.events(run_id):
            if e["event_type"].startswith(("tool.", "run.")):
                print(e["timestamp"][11:23], e["event_type"], str(e["payload"])[:300])
    assert done["status"] == "completed", done
    ws = (await env.api("GET", f"/workspaces/{run_id}")).json()
    assert "sum = 26" in "".join(e["output"] for e in ws["terminal"])
    assert {f["path"] for f in ws["files"]} == {"analyze.py", "report.md"}
    assert all(t["done"] for t in ws["todos"]) and ws["git"]["branch"] == "main"
    assert ws["git"]["commits"][0]["subject"] == "Add the analysis script and report" and ws["git"]["status"] == []
    assert "+Sum: 26" in ws["git"]["history"]
    artifact = ws["artifacts"][0]
    download = await env.api("GET", f"/artifacts/{artifact['id']}/content")
    assert download.text == "# Report\n\nSum: 26\n" and download.headers["content-disposition"].startswith("attachment")
    assert (await env.api("GET", f"/workspaces/{run_id}/file?path=../nexus.db")).status_code == 404
    other = await add_user(env, email="b@example.com", role="owner")
    for path in (
        f"/workspaces/{run_id}",
        f"/workspaces/{run_id}/file?path=report.md",
        f"/artifacts/{artifact['id']}/content",
    ):
        assert (await env.api("GET", path, headers=other)).status_code == 404
    for _ in range(100):  # the run ended, so its container is removed
        if run_id not in env.c.sandbox._containers:
            break
        await asyncio.sleep(0.1)
    assert run_id not in env.c.sandbox._containers


@needs_docker
async def test_python_and_shell_workflow_nodes_get_data_through_a_file_never_through_code(env: Env) -> None:
    def node(nid: str, kind: str, **config: Any) -> dict[str, Any]:
        return {"id": nid, "type": kind, "config": config}

    d = {
        "schema_version": 1,
        "nodes": [
            node("start", "start"),
            node("py", "python", code="print(open('input.txt').read().upper(), end='')"),
            node("sh", "shell", code="cat input.txt; echo ' done {{input}}'"),
            node("e", "end", output="{{sh.output}}"),
        ],
        "edges": [
            {"id": f"{a}-{b}", "source": a, "target": b} for a, b in (("start", "py"), ("py", "sh"), ("sh", "e"))
        ],
    }
    wf = (await env.api("POST", "/workflows", json={"name": "Code", "definition": d})).json()["id"]
    hostile = "x'; touch pwned; echo '$(id)"
    run_id = (await env.api("POST", f"/workflows/{wf}/runs", json={"input": hostile})).json()["run_id"]
    done = await env.wait_run(run_id, wait_s=90)
    assert done["status"] == "completed", done
    assert "uid=" not in done["output"] and "$(ID)" in done["output"]
    assert "{{input}}" in done["output"]  # code is literal: placeholders are not substituted into it
    files = {f["path"] for f in (await env.api("GET", f"/workspaces/{run_id}")).json()["files"]}
    assert files == {"input.txt"}


async def test_without_docker_the_tools_say_so(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    async def missing() -> str:
        return "Docker is not installed."

    monkeypatch.setattr(docker, "unavailable_reason", missing)
    status = (await env.api("GET", "/system/sandbox")).json()
    assert status["available"] is False and status["reason"] == "Docker is not installed."
    d = {
        "schema_version": 1,
        "nodes": [
            {"id": "start", "type": "start", "config": {}},
            {"id": "py", "type": "python", "config": {"code": "print(1)"}},
            {"id": "e", "type": "end", "config": {}},
        ],
        "edges": [{"id": "a", "source": "start", "target": "py"}, {"id": "b", "source": "py", "target": "e"}],
    }
    wf = (await env.api("POST", "/workflows", json={"name": "NoDocker", "definition": d})).json()["id"]
    run_id = (await env.api("POST", f"/workflows/{wf}/runs", json={})).json()["run_id"]
    done = await env.wait_run(run_id)
    assert done["status"] == "failed" and done["error"]["code"] == "sandbox_unavailable"
