"""A task cancelled at ANY await point of a database operation must leave the database usable and the shutdown
prompt (suspected cause of an intermittent test hang). Deterministic: the cancellation point is swept, not timed."""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path

import pytest
from app.db.base import Database
from app.services import external_ops as ext
from sqlalchemy import text


async def cancel_after(steps: int, work) -> None:  # type: ignore[no-untyped-def]
    """Run ``work`` and cancel it after ``steps`` turns of the event loop."""
    task = asyncio.ensure_future(work())
    for _ in range(steps):
        await asyncio.sleep(0)
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError, Exception):  # it may also have finished before the cancel
        await task


@pytest.mark.parametrize("kind", ["plain_session", "ledger_write"])
async def test_cancelling_at_every_await_point_never_hangs_the_shutdown(
    tmp_path: Path, template_db: Path, kind: str
) -> None:
    import shutil
    import sqlite3

    shutil.copy(template_db, tmp_path / "nexus.db")
    raw = sqlite3.connect(tmp_path / "nexus.db")
    raw.execute("INSERT INTO organizations (id,name,slug,settings,created_at) VALUES ('org','O','o','{}',0)")
    raw.commit()
    raw.close()
    db = Database(f"sqlite+aiosqlite:///{tmp_path / 'nexus.db'}")

    async def plain() -> None:
        async with db.session() as s:
            for _ in range(5):
                await s.execute(text("SELECT 1"))

    counter = {"n": 0}

    async def ledger() -> None:
        counter["n"] += 1
        key = f"cancel:sweep:{counter['n']}"  # a new operation per step: the sweep must not look like retries
        await ext.begin(
            db, organization_id="org", key=key, kind="model_call", target="c", idempotency="provider", input_value="x"
        )
        await ext.finish(db, organization_id="org", key=key, status="succeeded", output="ok")

    work = plain if kind == "plain_session" else ledger
    for steps in range(0, 40):
        await cancel_after(steps, work)
    # the database is still usable, and closing everything finishes promptly
    async with db.session() as s:
        assert (await s.execute(text("SELECT 1"))).scalar_one() == 1
        if kind == "ledger_write":  # whatever point it was cut at, the record is whole: never half-written
            rows = (await s.execute(text("SELECT status, attempts FROM external_operations"))).all()
            assert {tuple(r) for r in rows} <= {("started", 1), ("succeeded", 1)}
    await asyncio.wait_for(db.dispose(), timeout=10)
