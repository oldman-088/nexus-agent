"""A schema upgrade must never lose rows (SQLite rebuilds tables, which can cascade-delete if mishandled)."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

from alembic import command
from app.db.migrate import _config


def _seed(path: Path) -> None:
    db = sqlite3.connect(path)
    db.execute("INSERT INTO organizations (id,name,slug,settings,created_at) VALUES ('o','O','o','{}',0)")
    db.execute(
        "INSERT INTO agents (id,organization_id,name,description,avatar_color,enabled,current_version,created_at,"
        "updated_at) VALUES ('a','o','A','','x',1,1,0,0)"
    )
    db.execute(
        "INSERT INTO agent_versions (id,organization_id,agent_id,version,spec,note,created_at) "
        "VALUES ('v','o','a',1,'{}','',0)"
    )
    db.execute(
        "INSERT INTO runs (id,organization_id,agent_id,agent_version_id,status,input,state,last_sequence,created_at) "
        "VALUES ('r','o','a','v','completed','','{}',0,0)"
    )
    db.execute(
        "INSERT INTO approvals (id,organization_id,run_id,agent_id,tool_name,tool_input,status,requested_at,reason) "
        "VALUES ('p','o','r','a','t','{}','approved',0,'')"
    )
    db.commit()
    db.close()


def _counts(path: Path) -> tuple[int, int]:
    db = sqlite3.connect(path)
    out = tuple(db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("runs", "approvals"))  # noqa: S608
    db.close()
    return out  # type: ignore[return-value]


async def test_upgrading_and_downgrading_keeps_existing_rows(tmp_path: Path) -> None:
    path = tmp_path / "m.db"
    cfg = _config(f"sqlite+aiosqlite:///{path}")
    await asyncio.to_thread(command.upgrade, cfg, "0002")
    _seed(path)
    await asyncio.to_thread(command.upgrade, cfg, "head")
    assert _counts(path) == (1, 1)
    await asyncio.to_thread(command.downgrade, cfg, "0002")
    assert _counts(path) == (1, 1)
    await asyncio.to_thread(command.upgrade, cfg, "head")
    assert _counts(path) == (1, 1)
