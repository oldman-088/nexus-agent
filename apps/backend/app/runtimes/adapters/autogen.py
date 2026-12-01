"""Parent side of the AutoGen adapter: starts the isolated process and serves its model calls."""

from __future__ import annotations

import asyncio
import contextlib
import json
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from app.runtimes.base import RuntimeCapabilities

ADAPTER = Path(__file__).resolve().parents[5] / "workers" / "adapters" / "autogen"
LINE_LIMIT = 2_000_000
MAX_MESSAGES = 8

CAPABILITIES = RuntimeCapabilities(
    cancel=True, pause=False, resume=False, native_tools=False, text_action_protocol=False, checkpoints=False
)


class AdapterError(Exception):
    pass


def python() -> Path:
    return ADAPTER / ".venv" / "bin" / "python"


def installed() -> bool:
    return python().is_file()


@asynccontextmanager
async def _process() -> AsyncIterator[asyncio.subprocess.Process]:
    if not installed():
        raise AdapterError("The AutoGen adapter is not installed (scripts/install-adapter.sh autogen).")
    with tempfile.TemporaryDirectory(prefix="nexus-adapter-") as home:
        proc = await asyncio.create_subprocess_exec(
            str(python()),
            "-I",
            str(ADAPTER / "runner.py"),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            cwd=home,
            env={"PATH": "/usr/bin:/bin", "HOME": home},  # no NEXUS settings, keys or tokens
            limit=LINE_LIMIT,
        )
        try:
            yield proc
        finally:
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                await proc.wait()


async def converse(
    task: str,
    system: str,
    *,
    max_messages: int,
    model: Callable[[str, list[dict[str, str]]], Awaitable[str]],
    on_message: Callable[[str, str], Awaitable[None]],
    idle_timeout_s: float = 60.0,
) -> str:
    """Run one AutoGen team to completion and return the writer's last answer."""
    async with _process() as proc:
        assert proc.stdin is not None and proc.stdout is not None

        async def send(message: dict[str, Any]) -> None:
            assert proc.stdin is not None
            proc.stdin.write((json.dumps(message, ensure_ascii=False) + "\n").encode())
            await proc.stdin.drain()

        await send({"type": "start", "task": task, "system": system, "max_messages": max_messages})
        while True:
            try:
                line = await asyncio.wait_for(proc.stdout.readline(), idle_timeout_s)
                message = json.loads(line) if line else None
            except (TimeoutError, ValueError) as exc:
                raise AdapterError("The adapter stopped answering or sent something unreadable.") from exc
            if message is None:
                raise AdapterError("The adapter process ended unexpectedly.")
            kind = message.get("type")
            if kind == "model_request":
                await send({"type": "model_response", "content": await model(message["agent"], message["messages"])})
            elif kind == "agent_message":
                await on_message(str(message["agent"]), str(message["content"]))
            elif kind == "done":
                return str(message["output"])
            elif kind == "error":
                raise AdapterError(str(message.get("message")))
