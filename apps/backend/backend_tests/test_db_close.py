"""A cancelled query must never leave a database close that waits forever."""

from __future__ import annotations

import asyncio
import threading
import tomllib
from importlib.metadata import version
from pathlib import Path

import aiosqlite
from app.db import base  # importing it installs the guard


async def test_closing_a_connection_that_was_already_told_to_stop_returns() -> None:
    # What SQLAlchemy does when a task is cancelled while its connection is being discarded: the shielded graceful
    # close runs after (or across) a forced stop(). The worker thread exits on the first stop, so a close that asked it
    # to stop again waited forever, and with it the end of the event loop.
    conn = await aiosqlite.connect(":memory:")
    gate = threading.Event()
    busy = asyncio.ensure_future(conn._execute(gate.wait, 5))
    await asyncio.sleep(0)
    conn.stop()
    closing = asyncio.ensure_future(conn.close())
    await asyncio.sleep(0)
    gate.set()
    done, _ = await asyncio.wait({closing}, timeout=5)
    assert done, "close() is waiting for a worker thread that has exited"
    await asyncio.gather(closing, busy, return_exceptions=True)


def test_the_guard_is_for_the_installed_aiosqlite() -> None:
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    assert f"aiosqlite=={base.GUARDED_AIOSQLITE}" in project["project"]["dependencies"]
    assert version("aiosqlite") == base.GUARDED_AIOSQLITE
    assert aiosqlite.Connection.stop is base._stop_once
