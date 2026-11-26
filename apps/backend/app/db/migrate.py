"""Run Alembic migrations programmatically (used on startup and by tests)."""

from __future__ import annotations

import asyncio
from pathlib import Path

from alembic import command
from alembic.config import Config

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _config(url: str) -> Config:
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def _upgrade(url: str) -> None:
    command.upgrade(_config(url), "head")


async def upgrade_to_head(url: str) -> None:
    # Alembic's env runs its own event loop, so it must not run on the server's loop.
    await asyncio.to_thread(_upgrade, url)
