"""Workspaces: one per run. A disposable container does the work; the host keeps a safe copy and the record.

The container's ``/workspace`` is a size-limited tmpfs. After every action the files are copied out, so the
container can be removed at any time (run finished, timeout, cancel, restart) and recreated when needed.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import mimetypes
import shutil
import tempfile
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.capacity import MAX_SANDBOXES
from app.core.ids import new_id
from app.core.redact import redact
from app.db.base import Database
from app.db.models import Artifact, Workspace
from app.events.store import EventBus, append_event, publish_ephemeral

from . import docker, mirror
from .docker import ExecResult, Limits, SandboxError

log = logging.getLogger("nexus.sandbox")
TERMINAL_ENTRIES = 200
TERMINAL_OUTPUT = 20_000
COMMAND_PREVIEW = 4000
DIFF_LIMIT = 100_000
MAX_ARTIFACT = 20 * 1024 * 1024
RUN_OVER = ("run.completed", "run.failed", "run.cancelled", "run.paused")

_GIT_INFO = r"""
cd /workspace && git rev-parse --git-dir >/dev/null 2>&1 || exit 0
git branch --show-current
printf '\036'
git log -n 30 --format='%h%x09%ct%x09%s'
printf '\036'
git status --porcelain=v1 --untracked-files=all | head -n 200
printf '\036'
git add --all --intent-to-add >/dev/null 2>&1
git diff HEAD --no-color --no-ext-diff --no-textconv
printf '\036'
git log -n 10 -p --no-color --no-ext-diff --no-textconv --format='commit %h %s'
"""


@dataclass(frozen=True)
class RunRef:
    organization_id: str
    run_id: str
    agent_id: str | None = None
    source_runtime: str = "native"


@dataclass(frozen=True)
class WorkspaceHandle:
    """What a sandbox tool receives: the manager and which run it works for."""

    manager: SandboxManager
    ref: RunRef


class SandboxManager:
    def __init__(self, db: Database, bus: EventBus, root: Path, limits: Limits | None = None) -> None:
        self.db, self.bus = db, bus
        self.root = root
        self.limits = limits or Limits()
        self.label = hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:10]  # this installation only
        self._containers: dict[str, float] = {}  # run id -> last use
        self._locks: dict[str, asyncio.Lock] = {}
        self._background: set[asyncio.Task[None]] = set()

    # ------------------------------------------------------------------ lifecycle
    async def status(self) -> dict[str, Any]:
        reason = await docker.unavailable_reason()
        return {
            "available": reason is None,
            "reason": reason or "",
            "active": len(self._containers),
            "limits": {
                "memory": self.limits.memory,
                "cpus": self.limits.cpus,
                "processes": self.limits.pids,
                "disk_mb": self.limits.workspace_mb,
                "timeout_s": self.limits.exec_timeout_s,
                "network": "none",
            },
        }

    async def cleanup_leftovers(self) -> None:
        """Remove containers a previous process of this installation left behind."""
        if await docker.unavailable_reason() is not None:
            return
        code, out, _ = await docker.run(["ps", "-aq", "--filter", f"label=nexus.sandbox={self.label}"])
        if code == 0 and out.split():
            await docker.run(["rm", "-f", *out.decode().split()])

    def on_event(self, wire: dict[str, Any]) -> None:
        """A run that ended (or paused) no longer needs its container."""
        run_id = wire.get("run_id")
        if wire.get("event_type") in RUN_OVER and run_id in self._containers:
            task = asyncio.create_task(self.release(str(run_id)))
            self._background.add(task)
            task.add_done_callback(self._background.discard)

    def _name(self, run_id: str) -> str:
        return f"nexus-sbx-{self.label}-{run_id}"

    async def _remove(self, run_id: str) -> None:
        self._containers.pop(run_id, None)
        with contextlib.suppress(Exception):
            await docker.run(["rm", "-f", self._name(run_id)], timeout_s=30)

    async def reset(self, run_id: str) -> None:
        """Forget the run's container AND its host copy, so that the next action starts from nothing."""
        async with self._lock(run_id):
            await self._remove(run_id)
            await asyncio.to_thread(shutil.rmtree, self.files_dir(run_id), True)

    async def release(self, run_id: str) -> None:
        async with self._lock(run_id):
            if run_id in self._containers:
                await self._remove(run_id)

    async def shutdown(self) -> None:
        for task in list(self._background):
            with contextlib.suppress(Exception):
                await task
        for run_id in list(self._containers):
            await self._remove(run_id)

    def _lock(self, run_id: str) -> asyncio.Lock:
        return self._locks.setdefault(run_id, asyncio.Lock())

    def files_dir(self, run_id: str) -> Path:
        return self.root / "workspaces" / run_id

    def artifact_path(self, artifact_id: str) -> Path:
        return self.root / "artifacts" / artifact_id

    async def _container(self, run_id: str) -> str:
        """The run's running container, created (and refilled from the host copy) if necessary."""
        name = self._name(run_id)
        if run_id in self._containers:
            code, out, _ = await docker.run(["inspect", "-f", "{{.State.Running}}", name], timeout_s=20)
            if code == 0 and out.strip() == b"true":
                self._containers[run_id] = time.monotonic()
                return name
            await self._remove(run_id)
        reason = await docker.unavailable_reason()
        if reason is not None:
            raise SandboxError("sandbox_unavailable", reason)
        image = await docker.ensure_image()
        idle = sorted((t, r) for r, t in self._containers.items() if not self._lock(r).locked())
        while len(self._containers) >= MAX_SANDBOXES and idle:
            await self._remove(idle.pop(0)[1])
        if len(self._containers) >= MAX_SANDBOXES:
            raise SandboxError("sandbox_busy", "Too many sandboxes are busy. Try again shortly.")
        self._containers[run_id] = time.monotonic()
        try:
            code, _o, err = await docker.run(docker.run_args(name, self.label, image, self.limits), timeout_s=60)
            if code != 0:
                raise SandboxError("sandbox_start_failed", "The sandbox did not start: " + err.decode()[-300:])
            saved = self.files_dir(run_id)
            if saved.is_dir():
                archive = await asyncio.to_thread(mirror.pack, saved)
                code, _o, _e = await docker.run(
                    ["exec", "-i", name, "tar", "-C", "/workspace", "-xf", "-"], stdin=archive, timeout_s=120
                )
                if code != 0:
                    raise SandboxError("sandbox_restore_failed", "The workspace files could not be restored.")
            else:
                await docker.run(["exec", name, "git", "init", "-q", "-b", "main", "/workspace"])
                await docker.run(
                    [
                        "exec",
                        name,
                        "git",
                        "-C",
                        "/workspace",
                        "commit",
                        "-q",
                        "--allow-empty",
                        "-m",
                        "Workspace created",
                    ]
                )
        except BaseException:
            await asyncio.shield(self._remove(run_id))
            raise
        return name

    @asynccontextmanager
    async def _session(self, ref: RunRef) -> AsyncIterator[str]:
        async with self._lock(ref.run_id):
            name = await self._container(ref.run_id)
            try:
                yield name
            except asyncio.CancelledError:
                await asyncio.shield(self._remove(ref.run_id))  # cancel and emergency stop kill the processes
                raise

    # ------------------------------------------------------------------ actions
    async def execute(self, ref: RunRef, kind: str, argv: list[str], stdin: str, shown: str) -> ExecResult:
        def live(text: str) -> None:
            publish_ephemeral(
                self.bus,
                organization_id=ref.organization_id,
                event_type="sandbox.output",
                payload={"text": text},
                run_id=ref.run_id,
                agent_id=ref.agent_id,
                source_runtime=ref.source_runtime,
            )

        async with self._session(ref) as name:
            result = await docker.exec_capture(
                name,
                argv,
                stdin=stdin.encode(),
                limits=self.limits,
                timeout_s=self.limits.exec_timeout_s,
                on_output=live,
            )
            note = await self._settle(ref, name)
            await self._record(
                ref,
                {
                    "kind": kind,
                    "command": shown[:COMMAND_PREVIEW],
                    "output": result.output[-TERMINAL_OUTPUT:] + note,
                    "exit_code": result.exit_code,
                    "timed_out": result.timed_out,
                    "duration_ms": result.duration_ms,
                },
            )
        return result

    async def write(self, ref: RunRef, path: str, content: str) -> str:
        relative = mirror.safe_relative(path).as_posix()
        script = "import pathlib,sys;p=pathlib.Path(sys.argv[1]);p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(sys.stdin.buffer.read())"  # noqa: E501
        async with self._session(ref) as name:
            code, _o, err = await docker.run(
                ["exec", "-i", name, "timeout", "20", "python3", "-I", "-c", script, f"/workspace/{relative}"],
                stdin=content.encode(),
            )
            if code != 0:
                last = (err.decode().strip().splitlines() or ["unknown error"])[-1]
                raise SandboxError("write_failed", f"The file could not be written: {last[:200]}")
            await self._settle(ref, name)
            await self._record(ref, {"kind": "write", "command": relative, "output": "", "exit_code": 0})
        return relative

    async def put_files(self, ref: RunRef, directory: str, archive: bytes) -> None:
        """Replace ``/workspace/<directory>`` with the files of a tar built on the host (names are checked inside)."""
        relative = mirror.safe_relative(directory).as_posix()
        script = 'rm -rf "/workspace/$0" && mkdir -p "/workspace/$0" && tar -C "/workspace/$0" --no-same-owner -xf -'
        async with self._session(ref) as name:
            code, _o, err = await docker.run(
                ["exec", "-i", name, "timeout", "30", "sh", "-c", script, relative], stdin=archive, timeout_s=60
            )
            if code != 0:
                last = (err.decode().strip().splitlines() or ["unknown error"])[-1]
                raise SandboxError("write_failed", f"The files could not be placed in the sandbox: {last[:200]}")

    async def commit(self, ref: RunRef, message: str) -> ExecResult:
        return await self.execute(
            ref,
            "git",
            ["sh", "-c", 'cd /workspace && git add -A && git commit -q -F - && git log -n 1 --format="%h %s"'],
            message,
            "git commit",
        )

    async def set_todos(self, ref: RunRef, items: list[dict[str, Any]]) -> None:
        async with self._lock(ref.run_id):
            await self._record(ref, None, todos=items)

    def read(self, ref: RunRef, path: str) -> tuple[bytes, int]:
        return mirror.read(self.files_dir(ref.run_id), path)

    def listing(self, run_id: str) -> list[dict[str, object]]:
        root = self.files_dir(run_id)
        return mirror.listing(root) if root.is_dir() else []

    async def save_artifact(self, ref: RunRef, path: str) -> dict[str, Any]:
        """Keep a copy of a workspace file with the run, independent of later changes."""
        async with self._lock(ref.run_id):
            data, size = await asyncio.to_thread(mirror.read, self.files_dir(ref.run_id), path, MAX_ARTIFACT + 1)
            if size > MAX_ARTIFACT:
                raise SandboxError("artifact_too_large", "Artifacts are limited to 20 MB.")
            relative = mirror.safe_relative(path)
            artifact_id = new_id("art")
            target = self.artifact_path(artifact_id)
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            target.write_bytes(data)
            info = {"artifact_id": artifact_id, "name": relative.name, "path": relative.as_posix(), "size": size}
            async with self.db.session() as s:
                await self._ensure_row(s, ref)
                s.add(
                    Artifact(
                        id=artifact_id,
                        organization_id=ref.organization_id,
                        run_id=ref.run_id,
                        path=relative.as_posix(),
                        name=relative.name[:200],
                        size=size,
                        sha256=hashlib.sha256(data).hexdigest(),
                        content_type=mimetypes.guess_type(relative.name)[0] or "application/octet-stream",
                    )
                )
                await self._event(s, ref, "artifact.created", info)
                await s.commit()
        return info

    # ------------------------------------------------------------------ after each action
    async def _settle(self, ref: RunRef, name: str) -> str:
        """Kill leftover processes, copy the files and git state out. Returns a note for the terminal."""
        try:
            # kills everything but the container's init, so nothing keeps running between actions
            await docker.run(["exec", name, "sh", "-c", "kill -9 -1"], timeout_s=20)
            with tempfile.TemporaryFile() as archive:
                code, out, _e = await docker.run(
                    ["exec", name, "timeout", "60", "tar", "-C", "/workspace", "-cf", "-", "."], timeout_s=90
                )
                if code not in (0, 1):  # 1: a file changed while being read
                    raise SandboxError("sync_failed", "The workspace could not be read back.")
                archive.write(out)
                archive.seek(0)
                await asyncio.to_thread(mirror.unpack, archive, self.files_dir(ref.run_id))
            git = await docker.exec_capture(
                name, ["sh"], stdin=_GIT_INFO.encode(), limits=Limits(output_chars=3 * DIFF_LIMIT), timeout_s=20
            )
            await self._record(ref, None, git=_parse_git(git.output) if git.exit_code == 0 else None)
        except (SandboxError, mirror.MirrorError, TimeoutError) as exc:
            log.warning("sandbox discarded", extra={"run_id": ref.run_id})
            await self._remove(ref.run_id)
            return f"\n[sandbox reset: the last changes were not kept ({exc})]\n"
        return ""

    async def _ensure_row(self, s: Any, ref: RunRef) -> Workspace:
        row: Workspace | None = await s.get(Workspace, ref.run_id)
        if row is None:
            row = Workspace(run_id=ref.run_id, organization_id=ref.organization_id, terminal=[], git={}, todos=[])
            s.add(row)
            await s.flush()
        return row

    async def _event(self, s: Any, ref: RunRef, event_type: str, payload: dict[str, Any]) -> None:
        await append_event(
            s,
            organization_id=ref.organization_id,
            event_type=event_type,
            payload=payload,
            run_id=ref.run_id,
            agent_id=ref.agent_id,
            source_runtime=ref.source_runtime,
        )

    async def _record(
        self,
        ref: RunRef,
        entry: dict[str, Any] | None,
        *,
        git: dict[str, Any] | None = None,
        todos: list[dict[str, Any]] | None = None,
    ) -> None:
        async with self.db.session() as s:
            row = await self._ensure_row(s, ref)
            if entry is not None:
                clean = redact({"at": time.time(), **entry})
                row.terminal = [*row.terminal, clean][-TERMINAL_ENTRIES:]
            if git is not None:
                row.git = git
            if todos is not None:
                row.todos = todos
            row.updated_at = time.time()
            reason = "todos" if todos is not None else "git" if git is not None else "terminal"
            await self._event(s, ref, "workspace.updated", {"reason": reason})
            await s.commit()


def _parse_git(text: str) -> dict[str, Any]:
    parts = (text.split("\x1e") + [""] * 5)[:5]
    commits = []
    for line in parts[1].strip().splitlines():
        sha, _, rest = line.partition("\t")
        at, _, subject = rest.partition("\t")
        if at.isdigit():
            commits.append({"sha": sha, "at": int(at), "subject": subject})
    return {
        "branch": parts[0].strip(),
        "commits": commits,
        "status": [ln for ln in parts[2].splitlines() if ln.strip()],
        "diff": parts[3].lstrip("\n")[:DIFF_LIMIT],
        "history": parts[4].lstrip("\n")[:DIFF_LIMIT],
    }
