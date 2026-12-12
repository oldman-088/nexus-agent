"""Running a worker's own check commands in the sandbox, and reporting what really happened.

A model never gets a host shell. A worker may list commands (``"run": ["python3 -m unittest -q"]``); each one is split
into an argument list here, only a few programs are allowed, and the command runs in the isolated container (no
network, read-only root, limited memory/CPU/processes/time) on a copy of the files of the worker's own branch.
What comes back is the real exit code and output. Nothing here ever reaches a host process.

A check is only a PASS when every requested command ran, succeeded, and ran on the WHOLE snapshot. A snapshot that
does not fit the limits, or holds a file that cannot be read, is never cut down quietly: nothing is run and the
result is INCOMPLETE.
"""

from __future__ import annotations

import asyncio
import io
import re
import shlex
import tarfile
from dataclasses import dataclass
from typing import Protocol

from app.core.redact import redact_text
from app.sandbox.docker import SandboxError
from app.sandbox.manager import RunRef, SandboxManager
from app.software_team.gitrepo import GitError, Repo

ALLOWED_PROGRAMS = frozenset({"python", "python3"})  # the sandbox image holds Python (no pytest, no network to add it)
MAX_COMMANDS = 3
MAX_COMMAND_CHARS = 300
MAX_FILES = 300
MAX_BYTES = 4 * 1024 * 1024
OUTPUT_CHARS = 4000  # per command, as shown to a worker or a reviewer (the full output stays in the terminal record)
_SAFE_DIR = re.compile(r"[^A-Za-z0-9_.-]+")


@dataclass(frozen=True)
class Command:
    text: str  # as the worker wrote it
    argv: list[str]


@dataclass(frozen=True)
class Refused:
    text: str
    reason: str


@dataclass(frozen=True)
class CommandResult:
    command: str
    ran: bool  # False: it was not executed (refused, or the sandbox was not available)
    exit_code: int | None = None
    output: str = ""
    timed_out: bool = False
    truncated: bool = False
    reason: str = ""  # why it did not run
    incomplete: bool = False  # not run because the files to check were not all there

    @property
    def passed(self) -> bool:
        return self.ran and self.exit_code == 0 and not self.timed_out


def parse_commands(raw: object, limit: int = MAX_COMMANDS) -> tuple[list[Command], list[Refused]]:
    """The worker's list as argument lists. Whatever cannot be run safely is refused with a reason, never guessed."""
    ok: list[Command] = []
    refused: list[Refused] = []
    items = raw if isinstance(raw, list) else []
    for item in items[:limit]:
        text = str(item).strip()
        if not text or len(text) > MAX_COMMAND_CHARS:
            refused.append(Refused(text[:80], "empty or too long"))
            continue
        try:
            argv = shlex.split(text)
        except ValueError:
            refused.append(Refused(text, "the command could not be split into arguments"))
            continue
        if not argv or argv[0] not in ALLOWED_PROGRAMS:
            allowed = ", ".join(sorted(ALLOWED_PROGRAMS))
            refused.append(Refused(text, f"only these programs may be run: {allowed}"))
            continue
        if any(a in ("|", "||", "&", "&&", ";", ">", ">>", "<") for a in argv):
            refused.append(
                Refused(text, "pipes, redirects and command chains are not available: one program per command")
            )
            continue
        ok.append(Command(text, argv))
    if len(items) > limit:
        refused.append(Refused("(more)", f"at most {limit} commands are run"))
    return ok, refused


def workdir_for(task_key: str, attempt: int) -> str:
    return f"verify/{_SAFE_DIR.sub('_', task_key)[:40]}-a{attempt}"


class Verifier(Protocol):
    async def run(self, ref: RunRef, workdir: str, files: Files, commands: list[Command]) -> list[CommandResult]: ...


Files = list[tuple[str, str | bytes]]


class IncompleteSnapshot(Exception):
    """The files to check cannot all be placed in the sandbox."""


def _bytes(content: str | bytes) -> bytes:
    return content.encode() if isinstance(content, str) else content


def overflow(files: Files) -> str | None:
    """Why this snapshot is too big to be checked as a whole, or None."""
    if len(files) > MAX_FILES:
        return f"the project has {len(files)} files and at most {MAX_FILES} can be checked"
    total = sum(len(_bytes(content)) for _path, content in files)
    if total > MAX_BYTES:
        return f"the project is {total} bytes and at most {MAX_BYTES} can be checked"
    return None


async def snapshot(
    repo: Repo, ref: str, written: dict[str, str] | None = None, deleted: set[str] | None = None
) -> tuple[Files, list[str]]:
    """Every file of ``ref`` (as bytes) with ``written`` on top and without ``deleted``, and the unreadable paths."""
    over = written or {}
    files: dict[str, str | bytes] = {}
    missing: list[str] = []
    for path, _size in await repo.tree(ref):
        if path in over or path in (deleted or ()):
            continue
        if len(files) > MAX_FILES:  # already too many: the count is enough to refuse, no need to read the rest
            files[path] = b""
            continue
        try:
            files[path] = await repo.read_bytes(path, ref)
        except GitError:
            missing.append(path)
    files.update(over)
    return sorted(files.items()), missing


def not_checked(commands: list[Command], files: Files, missing: list[str]) -> list[CommandResult]:
    """The result of every command when the snapshot is not whole; empty when it is."""
    if missing:
        shown = ", ".join(repr(p) for p in missing[:5])
        why = f"{len(missing)} file(s) of the project could not be read: {shown}"
    else:
        why = overflow(files) or ""
    return [CommandResult(c.text, False, reason=why, incomplete=True) for c in commands] if why else []


def unforged(claim: str) -> str:
    """A worker's own words, which go next to the check report: they must not be able to look like it."""
    return re.sub(r"(?i)overall\s+check\s+result", "the worker's claim about checks", claim)


def verdict(results: list[CommandResult], refused: list[Refused] | None = None) -> str:
    """One of pass | fail | incomplete | not_run. Only "pass" means the change was checked and is fine."""
    if any(r.ran and not r.passed for r in results):
        return "fail"
    if any(r.incomplete for r in results):
        return "incomplete"
    ran = sum(r.ran for r in results)
    if not ran:
        return "not_run"
    return "pass" if ran == len(results) and not refused else "incomplete"


def pack_files(files: Files) -> bytes:
    """A tar of the files (relative names only). Built on the host, unpacked inside the container. All of them or
    none: a snapshot over the limits raises instead of being cut."""
    if why := overflow(files):
        raise IncompleteSnapshot(why)
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for path, content in files:
            data = _bytes(content)
            info = tarfile.TarInfo(path)
            info.size, info.mode, info.uid, info.gid = len(data), 0o644, 10001, 10001
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


class SandboxVerifier:
    def __init__(self, manager: SandboxManager) -> None:
        self.manager = manager
        self._turns: dict[str, asyncio.Lock] = {}  # per mission run

    async def run(self, ref: RunRef, workdir: str, files: Files, commands: list[Command]) -> list[CommandResult]:
        if stopped := not_checked(commands, files, []):
            return stopped
        # Every worker of a mission shares the run's sandbox. One check at a time, each in a container that starts
        # empty and is thrown away: no worker's code can see, change or leave something for another's check.
        async with self._turns.setdefault(ref.run_id, asyncio.Lock()):
            try:
                await self.manager.reset(ref.run_id)
                return await self._run_alone(ref, workdir, files, commands)
            finally:
                await asyncio.shield(self.manager.reset(ref.run_id))

    async def _run_alone(self, ref: RunRef, workdir: str, files: Files, commands: list[Command]) -> list[CommandResult]:
        results: list[CommandResult] = []
        try:
            await self.manager.put_files(ref, workdir, pack_files(files))
            for cmd in commands:
                # the model's words are only argument-list items; the shell sees just "$0" and "$@"
                argv = ["sh", "-c", 'cd "/workspace/$0" && exec "$@"', workdir, *cmd.argv]
                res = await self.manager.execute(ref, "verify", argv, "", cmd.text)
                results.append(
                    CommandResult(cmd.text, True, res.exit_code, redact_text(res.output), res.timed_out, res.truncated)
                )
        except SandboxError as exc:
            done = {r.command for r in results}
            results += [CommandResult(c.text, False, reason=exc.message) for c in commands if c.text not in done]
        return results


def render(results: list[CommandResult], refused: list[Refused] | None = None) -> str:
    """The same text goes to the worker (when it must fix something) and to the reviewer."""
    overall = verdict(results, refused)
    note = "" if overall == "pass" else " - this is NOT a pass"
    lines = [
        f"Overall check result: {overall.upper().replace('_', ' ')}{note}.",
        "Checks run in the isolated sandbox (no network); this is what they actually printed:",
    ]
    for r in results:
        if not r.ran:
            lines.append(f"- `{r.command}`: {'INCOMPLETE' if r.incomplete else 'NOT RUN'} ({r.reason})")
            continue
        status = "timed out" if r.timed_out else f"exit {r.exit_code}"
        tail = r.output[-OUTPUT_CHARS:]
        cut = " (output cut)" if r.truncated or len(r.output) > OUTPUT_CHARS else ""
        body = "\n".join(f"  | {line}" for line in tail.rstrip().splitlines())
        lines.append(f"- `{r.command}`: {status}{cut}\n{body}")
    for x in refused or []:
        lines.append(f"- `{x.text}`: NOT RUN ({x.reason})")
    return "\n".join(lines)
