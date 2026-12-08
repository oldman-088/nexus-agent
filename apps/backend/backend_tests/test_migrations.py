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


async def test_ledger_and_connection_columns_keep_rows_written_before_them(tmp_path: Path) -> None:
    """Databases that already hold ledger rows and connections (migrations 0011 and 0012) take 0013 without loss."""
    path = tmp_path / "ledger.db"
    cfg = _config(f"sqlite+aiosqlite:///{path}")
    await asyncio.to_thread(command.upgrade, cfg, "0012")
    db = sqlite3.connect(path)
    db.execute("INSERT INTO organizations (id,name,slug,settings,created_at) VALUES ('o','O','o','{}',0)")
    db.execute(
        "INSERT INTO external_operations (id,organization_id,op_key,kind,target,status,idempotency,attempts,settled,"
        "input_digest,output,history,created_at,updated_at) VALUES ('x','o','model:m:t:1','model_call','c',"
        "'unknown','provider',2,0,'d','\"hi\"','[{\"status\": \"started\", \"epoch\": \"e1\"}]',0,0)"
    )
    db.commit()
    db.close()
    await asyncio.to_thread(command.upgrade, cfg, "head")
    db = sqlite3.connect(path)
    row = db.execute(
        "SELECT status, attempts, epoch, transport_keys, output_chars, output FROM external_operations WHERE id='x'"
    ).fetchone()
    index = db.execute("SELECT name FROM sqlite_master WHERE name='ix_external_operations_org_kind_status'").fetchone()
    db.close()
    assert row == ("unknown", 2, None, None, 0, '"hi"') and index is not None  # old rows read as "nothing recorded yet"
    await asyncio.to_thread(command.downgrade, cfg, "0012")
    db = sqlite3.connect(path)
    assert db.execute("SELECT count(*) FROM external_operations").fetchone()[0] == 1
    db.close()
