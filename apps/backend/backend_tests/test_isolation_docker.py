"""The isolation of the real sandbox, asked of a real Docker daemon: one container per run, nothing left between
checks, nothing writable beyond the container's own temporary folders, and no way out through a link."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from app.sandbox import docker, mirror
from app.sandbox.docker import SandboxError
from app.sandbox.manager import RunRef
from app.workforce.verify import Command, SandboxVerifier

from .conftest import Env
from .test_sandbox import Box, box, needs_docker, py, sh  # noqa: F401  (box is a fixture)

pytestmark = needs_docker


async def _inspect(name: str) -> dict:  # type: ignore[type-arg]
    code, out, err = await docker.run(["inspect", name])
    assert code == 0, err.decode()
    return json.loads(out)[0]  # type: ignore[no-any-return]


async def test_each_run_has_its_own_container_and_sees_nothing_of_another(box: Box, env: Env) -> None:  # noqa: F811
    mgr, ref = box
    assert ref.agent_id is not None
    _conv, second_run = await env.chat(ref.agent_id, "y")
    await env.wait_run(second_run)
    other = RunRef(ref.organization_id, second_run, ref.agent_id)
    try:
        await sh(box, "echo mine > /workspace/a.txt; echo mine > /tmp/a.txt")
        seen = await sh((mgr, other), "cat /workspace/a.txt /tmp/a.txt 2>&1; hostname")
        assert "mine" not in seen.output
        first, second = await _inspect(mgr._name(ref.run_id)), await _inspect(mgr._name(other.run_id))
        assert first["Id"] != second["Id"]
        for info in (first, second):
            host = info["HostConfig"]
            assert info["Mounts"] == [] and not host["Binds"] and not host["VolumesFrom"]  # nothing of the host
            assert host["NetworkMode"] == "none" and host["ReadonlyRootfs"] and not host["Privileged"]
            assert host["CapDrop"] == ["ALL"] and not host["CapAdd"] and "no-new-privileges" in host["SecurityOpt"]
            assert host["PidMode"] == "" and host["IpcMode"] == "private" and info["Config"]["User"] == "10001:10001"
    finally:
        await mgr.release(other.run_id)


async def test_a_check_finds_nothing_of_the_check_before_it(box: Box) -> None:  # noqa: F811
    mgr, ref = box
    leave = "open('/tmp/left','w').write('x'); open('/workspace/left','w').write('x')"
    look = "import os; print(os.path.exists('/tmp/left'), os.path.exists('/workspace/left'))"
    verifier = SandboxVerifier(mgr)
    ran = await verifier.run(ref, "verify/t1-a1", [("a.py", leave)], [Command("a", ["python3", "a.py"])])
    assert ran[0].passed, ran[0].output
    ran = await verifier.run(ref, "verify/t2-a1", [("b.py", look)], [Command("b", ["python3", "b.py"])])
    assert ran[0].output.strip() == "False False"


async def test_only_the_temporary_folders_of_the_container_can_be_written(box: Box) -> None:  # noqa: F811
    probe = (
        "import os\n"
        "found = set()\n"
        "for top, dirs, _files in os.walk('/'):\n"
        "    if top in ('/proc', '/sys'):\n"
        "        dirs[:] = []\n"
        "        continue\n"
        "    try:\n"
        "        path = os.path.join(top, '.probe')\n"
        "        open(path, 'x').close(); os.remove(path); found.add(top)\n"
        "    except OSError:\n"
        "        pass\n"
        "print(sorted(found))\n"
    )
    out = (await py(box, probe)).output.strip()
    writable = [p.strip(" '") for p in out.strip("[]").split(",")]
    allowed = ("/workspace", "/tmp", "/dev/shm", "/dev/mqueue")  # noqa: S108  (inside the container only)
    assert writable and all(p.startswith(allowed) for p in writable), writable


async def test_a_link_out_of_the_workspace_takes_nothing_to_the_host(box: Box, tmp_path: Path) -> None:  # noqa: F811
    mgr, ref = box
    secret = tmp_path / "host-secret.txt"
    secret.write_text("HOST-ONLY-VALUE")
    victim = tmp_path / "victim"
    victim.mkdir()
    r = await sh(
        box,
        f"cd /workspace && ln -s {secret} host_file && ln -s /etc/passwd passwd && ln -s / root "
        f"&& ln -s {victim} out && ln -s ../../../../.. up && echo ok > real.txt; "
        "cat host_file 2>&1; echo z > out/written 2>&1; echo z > up/etc/written 2>&1; true",
    )
    assert "HOST-ONLY-VALUE" not in r.output
    assert list(victim.iterdir()) == [] and secret.read_text() == "HOST-ONLY-VALUE"
    kept = mgr.files_dir(ref.run_id)
    assert (kept / "real.txt").read_text() == "ok\n"
    assert not [p for p in kept.rglob("*") if p.is_symlink()]
    for path in ("host_file", "passwd", "root/etc/passwd", "up/etc/passwd"):
        with pytest.raises(mirror.MirrorError):
            mgr.read(ref, path)
        with pytest.raises((mirror.MirrorError, SandboxError)):
            await mgr.save_artifact(ref, path)


async def test_placing_files_over_a_link_replaces_the_link_not_its_target(box: Box) -> None:  # noqa: F811
    mgr, ref = box
    await sh(box, "mkdir /tmp/target && echo keep > /tmp/target/keep && ln -s /tmp/target /workspace/dir")
    await mgr.put_files(ref, "dir", mirror.pack(_folder_with_one_file(mgr.root)))
    r = await sh(box, "ls /tmp/target; test -L /workspace/dir && echo LINK || cat /workspace/dir/new.txt")
    assert r.output.split() == ["keep", "new"]


def _folder_with_one_file(root: Path) -> Path:
    source = root / "one"
    source.mkdir(exist_ok=True)
    (source / "new.txt").write_text("new\n")
    return source
