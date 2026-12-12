"""A cancelled query must never leave a database close that waits forever."""

from __future__ import annotations

import asyncio
import threading

import aiosqlite
from app.db import base  # noqa: F401 - importing it installs the guard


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
