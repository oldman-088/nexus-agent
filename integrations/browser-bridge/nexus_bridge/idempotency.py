"""Durable idempotency records for the bridge (SQLite, in the bridge's state directory).

Why: a request key must keep meaning "this exact request" across a bridge restart, a backend restart, a browser
refresh and a Tampermonkey restart. Holding keys in memory (the first design) forgot them whenever the bridge process
ended, which turned a safe "same key, no second delivery" into a second delivery.

Rules this module enforces:

* one record per key; the key is bound to the DIGEST of its payload (the prompt text, or the command and its
  arguments). The same key with a different payload is a conflict and is refused: it is never answered with the
  original request as if it were the same one;
* a record is written BEFORE the request is queued, and updated at every state change, so a crash leaves a record that
  says how far the request got;
* after a restart, a request that had been handed to the page (``dispatched``) can no longer be followed: it becomes
  ``uncertain`` (it may have been delivered). One that was never handed over becomes ``cancelled`` (certainly not
  delivered). Neither is dropped;
* retention: finished records (``completed`` / ``failed`` / ``cancelled``) are removed after ``retention_s``.
  ``uncertain`` and unfinished records are NEVER removed automatically.

The prompt text itself is not stored, only its digest. The answer text is kept (clipped) so a duplicate can return
the original result without asking the page again.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import secrets
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger("nexus.bridge.idempotency")

FINISHED = ("completed", "failed", "cancelled")
DEFAULT_RETENTION_S = 14 * 24 * 3600
MAX_CONTENT = 200_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS operations (
    idempotency_key TEXT PRIMARY KEY,
    request_id      TEXT NOT NULL,
    kind            TEXT NOT NULL,
    digest          TEXT NOT NULL,
    tab_id          TEXT NOT NULL,
    status          TEXT NOT NULL,
    dispatched      INTEGER NOT NULL DEFAULT 0,
    content         TEXT NOT NULL DEFAULT '',
    data            TEXT,
    error           TEXT,
    timeout_ms      INTEGER NOT NULL DEFAULT 0,
    created_at      REAL NOT NULL,
    updated_at      REAL NOT NULL,
    finished_at     REAL
);
CREATE INDEX IF NOT EXISTS ix_operations_request ON operations (request_id);
CREATE INDEX IF NOT EXISTS ix_operations_status_updated ON operations (status, updated_at);
"""


def payload_digest(
    kind: str, text: str | None = None, command: str | None = None, args: dict[str, Any] | None = None
) -> str:
    """Identifies WHAT was asked, not where: a retry after a refresh may reach a different tab id."""
    body = {"kind": kind, "text": text, "command": command, "args": args or {}}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


@dataclass
class Record:
    key: str
    request_id: str
    kind: str
    digest: str
    tab_id: str
    status: str
    dispatched: bool
    content: str
    data: dict[str, Any] | None
    error: dict[str, str] | None
    timeout_ms: int
    created_at: float
    updated_at: float
    finished_at: float | None

    @property
    def final(self) -> bool:
        return self.status in (*FINISHED, "uncertain")


def _record(row: sqlite3.Row) -> Record:
    return Record(
        key=row["idempotency_key"],
        request_id=row["request_id"],
        kind=row["kind"],
        digest=row["digest"],
        tab_id=row["tab_id"],
        status=row["status"],
        dispatched=bool(row["dispatched"]),
        content=row["content"],
        data=json.loads(row["data"]) if row["data"] else None,
        error=json.loads(row["error"]) if row["error"] else None,
        timeout_ms=int(row["timeout_ms"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        finished_at=row["finished_at"],
    )


class IdempotencyStore:
    def __init__(self, state_dir: Path, retention_s: float = DEFAULT_RETENTION_S) -> None:
        state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = state_dir / "idempotency.sqlite3"
        self.retention_s = retention_s
        with self._db() as db:
            db.executescript(SCHEMA)
            row = db.execute("SELECT value FROM meta WHERE name = 'epoch'").fetchone()
            if row is None:  # a new store: the backend can tell that earlier keys are gone
                db.execute("INSERT INTO meta (name, value) VALUES ('epoch', ?)", (secrets.token_hex(8),))
        with self._db() as db:
            self.epoch: str = db.execute("SELECT value FROM meta WHERE name = 'epoch'").fetchone()["value"]
        with contextlib.suppress(OSError):
            self.path.chmod(0o600)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")  # a record that was acknowledged must survive a power cut
            with db:
                yield db

    # ------------------------------------------------------------------ reads
    def get(self, key: str) -> Record | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM operations WHERE idempotency_key = ?", (key,)).fetchone()
        return _record(row) if row else None

    def by_request(self, request_id: str) -> Record | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM operations WHERE request_id = ?", (request_id,)).fetchone()
        return _record(row) if row else None

    def counts(self) -> dict[str, int]:
        with self._db() as db:
            rows = db.execute("SELECT status, COUNT(*) AS n FROM operations GROUP BY status").fetchall()
        return {r["status"]: int(r["n"]) for r in rows}

    # ------------------------------------------------------------------ writes
    def create(
        self, *, key: str, request_id: str, kind: str, digest: str, tab_id: str, timeout_ms: int
    ) -> Record | None:
        """Record a new request. Returns None when the key was taken in the meantime (the caller reads it back)."""
        now = time.time()
        try:
            with self._db() as db:
                db.execute(
                    "INSERT INTO operations (idempotency_key, request_id, kind, digest, tab_id, status, timeout_ms,"
                    " created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'queued', ?, ?, ?)",
                    (key, request_id, kind, digest, tab_id, timeout_ms, now, now),
                )
        except sqlite3.IntegrityError:
            return None
        return self.get(key)

    def update(
        self,
        request_id: str,
        *,
        status: str,
        dispatched: bool | None = None,
        content: str | None = None,
        data: dict[str, Any] | None = None,
        error: dict[str, str] | None = None,
        finished: bool = False,
    ) -> None:
        now = time.time()
        sets = ["status = ?", "updated_at = ?"]
        args: list[Any] = [status, now]
        if dispatched is not None:
            sets.append("dispatched = ?")
            args.append(1 if dispatched else 0)
        if content is not None:
            sets.append("content = ?")
            args.append(content[:MAX_CONTENT])
        if data is not None:
            sets.append("data = ?")
            args.append(json.dumps(data, default=str)[:MAX_CONTENT])
        if error is not None:
            sets.append("error = ?")
            args.append(json.dumps(error))
        if finished:
            sets.append("finished_at = ?")
            args.append(now)
        args.append(request_id)
        with self._db() as db:
            # a final answer is never overwritten by a late event
            db.execute(
                f"UPDATE operations SET {', '.join(sets)} WHERE request_id = ? AND status NOT IN "  # noqa: S608
                "('completed','failed','cancelled','uncertain')",
                args,
            )

    def complete_uncertain(self, request_id: str, content: str) -> bool:
        """The answer of an ``uncertain`` request was read from the page afterwards. The one way out of that state."""
        now = time.time()
        with self._db() as db:
            done = db.execute(
                "UPDATE operations SET status = 'completed', content = ?, error = NULL, updated_at = ?,"
                " finished_at = ? WHERE request_id = ? AND status = 'uncertain'",
                (content[:MAX_CONTENT], now, now, request_id),
            )
        return done.rowcount == 1

    def recover(self) -> dict[str, int]:
        """After a restart: nothing that was running can still be followed. Never silently dropped or retried."""
        now = time.time()
        err_uncertain = json.dumps(
            {"code": "UNCERTAIN_SUBMISSION", "message": "The bridge restarted while this request was with the page."}
        )
        err_never = json.dumps(
            {"code": "BRIDGE_RESTARTED", "message": "The bridge restarted before this request reached the page."}
        )
        with self._db() as db:
            a = db.execute(
                "UPDATE operations SET status = 'uncertain', error = ?, updated_at = ?, finished_at = ? "
                "WHERE status IN ('queued','running') AND dispatched = 1",
                (err_uncertain, now, now),
            ).rowcount
            b = db.execute(
                "UPDATE operations SET status = 'cancelled', error = ?, updated_at = ?, finished_at = ? "
                "WHERE status IN ('queued','running') AND dispatched = 0",
                (err_never, now, now),
            ).rowcount
        return {"uncertain": a, "cancelled": b}

    def prune(self, now: float | None = None) -> int:
        """Remove FINISHED records past retention. Uncertain and unfinished ones stay until somebody settles them."""
        cutoff = (now or time.time()) - self.retention_s
        with self._db() as db:
            return db.execute(
                "DELETE FROM operations WHERE status IN ('completed','failed','cancelled') AND updated_at < ?",
                (cutoff,),
            ).rowcount
