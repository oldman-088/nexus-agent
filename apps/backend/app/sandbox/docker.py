"""The only place that talks to Docker. Argument lists only: nothing is interpreted by a host shell."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

DOCKERFILE = Path(__file__).resolve().parents[4] / "infrastructure" / "docker" / "sandbox.Dockerfile"


@dataclass(frozen=True)
class Limits:
    memory: str = "512m"
    cpus: str = "1"
    pids: int = 128
    workspace_mb: int = 128
    tmp_mb: int = 64
    exec_timeout_s: int = 60
    output_chars: int = 100_000


@dataclass(frozen=True)
class ExecResult:
    exit_code: int
    output: str
    truncated: bool
    timed_out: bool
    duration_ms: int


class SandboxError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def image_tag() -> str:
    """Changes whenever the Dockerfile does, so an old image is never reused by mistake."""
    return "nexus-sandbox:" + hashlib.sha256(DOCKERFILE.read_bytes()).hexdigest()[:12]


async def run(args: list[str], *, stdin: bytes | None = None, timeout_s: float = 60.0) -> tuple[int, bytes, bytes]:
    """One docker CLI call. The process is killed if it overruns or the caller is cancelled."""
    proc = await asyncio.create_subprocess_exec(
        "docker",
        *args,
        stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(timeout_s):
            out, err = await proc.communicate(stdin)
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        raise
    return proc.returncode or 0, out, err


async def unavailable_reason() -> str | None:
    if shutil.which("docker") is None:
        return "Docker is not installed."
    try:
        code, _out, _err = await run(["version", "--format", "{{.Server.Version}}"], timeout_s=10)
    except (TimeoutError, OSError):
        return "Docker did not answer."
    return None if code == 0 else "The Docker daemon is not running or this user may not use it."


async def ensure_image() -> str:
    tag = image_tag()
    code, _o, _e = await run(["image", "inspect", tag, "--format", "ok"], timeout_s=20)
    if code != 0:
        # building needs the network once; running never does
        code, _o, err = await run(
            ["build", "-q", "-t", tag, "-f", str(DOCKERFILE), str(DOCKERFILE.parent)], timeout_s=600
        )
        if code != 0:
            raise SandboxError("image_build_failed", "The sandbox image could not be built: " + err.decode()[-400:])
    return tag


# PID 1: a shell that waits. It cannot be killed from inside the container and it reaps orphaned processes,
# so "kill everything" between actions leaves the container itself running.
KEEPER = "while :; do sleep 3600 & wait; done"


def run_args(name: str, label: str, image: str, limits: Limits) -> list[str]:
    """Every restriction of the sandbox, in one place."""
    tmpfs = "rw,exec,nosuid,nodev,uid=10001,gid=10001,mode=0700"  # inside the container only
    return [
        "run", "--detach",
        "--name", name,
        "--label", f"nexus.sandbox={label}",
        "--network", "none",
        "--read-only",
        "--tmpfs", f"/workspace:{tmpfs},size={limits.workspace_mb}m",
        "--tmpfs", f"/tmp:{tmpfs},size={limits.tmp_mb}m",  # noqa: S108
        "--memory", limits.memory,
        "--memory-swap", limits.memory,
        "--cpus", limits.cpus,
        "--pids-limit", str(limits.pids),
        "--ulimit", "nofile=512:512",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--user", "10001:10001",
        "--workdir", "/workspace",
        "--env", "HOME=/tmp",
        "--env", "GIT_AUTHOR_NAME=NEXUS agent",
        "--env", "GIT_AUTHOR_EMAIL=agent@nexus.invalid",
        "--env", "GIT_COMMITTER_NAME=NEXUS agent",
        "--env", "GIT_COMMITTER_EMAIL=agent@nexus.invalid",
        image, "sh", "-c", KEEPER,
    ]  # fmt: skip


async def exec_capture(
    container: str,
    argv: list[str],
    *,
    stdin: bytes,
    limits: Limits,
    timeout_s: int,
    on_output: Callable[[str], None] | None = None,
) -> ExecResult:
    """Run a command in the container with a hard time limit and a bounded amount of captured output."""
    loop = asyncio.get_running_loop()
    started = loop.time()
    proc = await asyncio.create_subprocess_exec(
        "docker", "exec", "-i", container, "timeout", "-s", "KILL", str(timeout_s), *argv,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )  # fmt: skip
    assert proc.stdin is not None and proc.stdout is not None
    kept: list[str] = []
    size = 0
    truncated = False

    async def pump() -> None:
        nonlocal size, truncated
        assert proc.stdout is not None
        while chunk := await proc.stdout.read(4096):
            text = chunk.decode("utf-8", "replace")
            room = limits.output_chars - size
            if room <= 0:
                truncated = True
                continue  # keep draining so the process cannot block on a full pipe
            truncated = truncated or len(text) > room
            text = text[:room]
            size += len(text)
            kept.append(text)
            if on_output is not None:
                on_output(text)

    async def feed() -> None:
        assert proc.stdin is not None
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            proc.stdin.write(stdin)
            await proc.stdin.drain()
        proc.stdin.close()

    hung = False
    try:
        async with asyncio.timeout(timeout_s + 15):
            await asyncio.gather(feed(), pump())
            await proc.wait()
    except TimeoutError:
        hung = True
    finally:
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
    elapsed = loop.time() - started
    code = proc.returncode if proc.returncode is not None else -9
    timed_out = hung or (code in (124, 137, -9) and elapsed >= timeout_s)
    return ExecResult(code, "".join(kept), truncated, timed_out, int(elapsed * 1000))
