"""Alembic environment. The URL comes from NEXUS_DATABASE_URL or the backend settings."""

from __future__ import annotations

import asyncio

from alembic import context
from app.core.config import Settings
from app.db import models  # noqa: F401  (register tables)
from app.db.base import Base, make_engine
from sqlalchemy.engine import Connection

target_metadata = Base.metadata


def _url() -> str:
    return context.config.get_main_option("sqlalchemy.url") or Settings.from_env().db_url


def _run(connection: Connection) -> None:
    context.configure(
        connection=connection, target_metadata=target_metadata, render_as_batch=connection.dialect.name == "sqlite"
    )
    with context.begin_transaction():
        context.run_migrations()


async def _run_async() -> None:
    engine = make_engine(_url(), foreign_keys=False)
    async with engine.connect() as connection:
        await connection.run_sync(_run)
    await engine.dispose()


def run_migrations_online() -> None:
    asyncio.run(_run_async())


run_migrations_online()
