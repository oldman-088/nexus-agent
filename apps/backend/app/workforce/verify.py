"""Running a worker's own check commands in the sandbox, and reporting what really happened.

A model never gets a host shell. A worker may list commands (``"run": ["python3 -m unittest -q"]``); each one is split
into an argument list here, only a few programs are allowed, and the command runs in the isolated container (no
network, read-only root, limited memory/CPU/processes/time) on a copy of the files of the worker's own branch.
What comes back is the real exit code and output. Nothing here ever reaches a host process.
"""

from __future__ import annotations

import io
import re
import shlex
import tarfile
from dataclasses import dataclass
from typing import Protocol

from app.core.redact import redact_text
from app.sandbox.docker import SandboxError
from app.sandbox.manager import RunRef, SandboxManager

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

    @property
    def passed(self) -> bool:
        return self.ran and self.exit_code == 0 and not self.timed_out


def parse_commands(raw: object) -> tuple[list[Command], list[Refused]]:
    """The worker's list as argument lists. Whatever cannot be run safely is refused with a reason, never guessed."""
    ok: list[Command] = []
    refused: list[Refused] = []
    items = raw if isinstance(raw, list) else []
    for item in items[:MAX_COMMANDS]:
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
    if len(items) > MAX_COMMANDS:
        refused.append(Refused("(more)", f"at most {MAX_COMMANDS} commands are run"))
    return ok, refused


def workdir_for(task_key: str, attempt: int) -> str:
    return f"verify/{_SAFE_DIR.sub('_', task_key)[:40]}-a{attempt}"


class Verifier(Protocol):
    async def run(
        self, ref: RunRef, workdir: str, files: list[tuple[str, str]], commands: list[Command]
    ) -> list[CommandResult]: ...


def pack_files(files: list[tuple[str, str]]) -> bytes:
    """A tar of the files (relative names only). Built on the host, unpacked inside the container."""
    out = io.BytesIO()
    total = 0
    with tarfile.open(fileobj=out, mode="w") as tar:
        for path, content in files[:MAX_FILES]:
            data = content.encode()
            total += len(data)
            if total > MAX_BYTES:
                break
            info = tarfile.TarInfo(path)
            info.size, info.mode, info.uid, info.gid = len(data), 0o644, 10001, 10001
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


class SandboxVerifier:
    def __init__(self, manager: SandboxManager) -> None:
        self.manager = manager

    async def run(
        self, ref: RunRef, workdir: str, files: list[tuple[str, str]], commands: list[Command]
    ) -> list[CommandResult]:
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
    lines = ["Checks run in the isolated sandbox (no network); this is what they actually printed:"]
    for r in results:
        if not r.ran:
            lines.append(f"- `{r.command}`: NOT RUN ({r.reason})")
            continue
        status = "timed out" if r.timed_out else f"exit {r.exit_code}"
        tail = r.output[-OUTPUT_CHARS:]
        cut = " (output cut)" if r.truncated or len(r.output) > OUTPUT_CHARS else ""
        lines.append(f"- `{r.command}`: {status}{cut}\n{tail.rstrip()}")
    for x in refused or []:
        lines.append(f"- `{x.text}`: NOT RUN ({x.reason})")
    return "\n".join(lines)
