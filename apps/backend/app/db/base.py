from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import aiosqlite
from sqlalchemy import MetaData, event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


# The guard below replaces a method of aiosqlite and reads its private ``_running`` flag, so it is valid for exactly
# this release (pinned in apps/backend/pyproject.toml). Before moving the pin, read aiosqlite's ``Connection.stop`` and
# ``close`` again and run test_db_close.py; test_the_guard_is_for_the_installed_aiosqlite fails until then.
GUARDED_AIOSQLITE = "0.22.1"
_stop_connection = aiosqlite.Connection.stop


def _stop_once(self: aiosqlite.Connection) -> Any:
    """aiosqlite's worker thread exits on the first ``stop()``; a second one returns a future nobody resolves.

    SQLAlchemy does ask twice when a task is cancelled while its connection is being discarded (a forced stop next to
    the shielded ``close()``), and the close then waits forever, as does everything that waits for it at shutdown."""
    return _stop_connection(self) if self._running else None


aiosqlite.Connection.stop = _stop_once  # type: ignore[method-assign]


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


def make_engine(url: str, *, foreign_keys: bool = True) -> AsyncEngine:
    """``foreign_keys=False`` is for migrations only: SQLite alters a table by rebuilding it, and dropping the old
    table with enforcement on would cascade-delete the rows that reference it."""
    engine = create_async_engine(url, future=True, pool_pre_ping=not url.startswith("sqlite"))
    if url.startswith("sqlite"):

        @event.listens_for(engine.sync_engine, "connect")
        def _sqlite_pragmas(dbapi_conn: Any, _record: Any) -> None:
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute(f"PRAGMA foreign_keys={'ON' if foreign_keys else 'OFF'}")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.close()

    return engine


class Database:
    def __init__(self, url: str, bus: Any = None) -> None:
        self.url = url
        self.bus = bus
        self.engine = make_engine(url)
        self.sessionmaker = async_sessionmaker(self.engine, expire_on_commit=False)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        session = self.sessionmaker()
        session.sync_session.info["bus"] = self.bus
        try:
            yield session
        finally:
            # Closing is shielded: a task cancelled in the middle of a statement (a shutdown, a stop) must still hand
            # its connection back cleanly, or the driver thread is left half-closed and the process hangs at exit.
            await asyncio.shield(session.close())

    async def dispose(self) -> None:
        await self.engine.dispose()
