"""Backup and restore of the local state (SQLite only).

    python -m app.backup create  nexus-backup.tar.gz
    python -m app.backup restore nexus-backup.tar.gz        # only into an empty state folder

The archive contains the secret key that decrypts stored credentials: keep it as safe as a password.
PostgreSQL installations use ``pg_dump`` / ``pg_restore`` and copy the same files.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import tarfile
import tempfile
from pathlib import Path

from app.core.config import Settings

DATABASE = "nexus.db"
EXTRA = ("secret.key", "repos", "sandbox")


class BackupError(Exception):
    pass


def create(settings: Settings, target: Path) -> Path:
    if settings.database_url:
        raise BackupError("This installation uses an external database: use pg_dump and copy the state folder.")
    source = settings.state_dir / DATABASE
    if not source.is_file():
        raise BackupError(f"There is no database at {source}.")
    if target.exists():
        raise BackupError(f"{target} already exists; it is not overwritten.")
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / DATABASE
        src, dst = sqlite3.connect(source), sqlite3.connect(copy)
        try:
            src.backup(dst)  # consistent even while the application is running
        finally:
            src.close()
            dst.close()
        handle = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(handle, "wb") as raw, tarfile.open(fileobj=raw, mode="w:gz") as tar:
            tar.add(copy, arcname=DATABASE)
            for name in EXTRA:
                path = settings.state_dir / name
                if path.exists():
                    tar.add(path, arcname=name)
    return target


def restore(settings: Settings, archive: Path) -> None:
    if settings.database_url:
        raise BackupError("This installation uses an external database: use pg_restore.")
    state = settings.state_dir
    if state.exists() and any(state.iterdir()):
        raise BackupError(f"{state} is not empty. Move it away first; nothing is overwritten.")
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tarfile.open(archive, mode="r:gz") as tar:
        names = tar.getnames()
        if DATABASE not in names or any(n.split("/")[0] not in (DATABASE, *EXTRA) for n in names):
            raise BackupError("This is not a NEXUS backup.")
        tar.extractall(state, filter="data")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.backup")
    parser.add_argument("action", choices=("create", "restore"))
    parser.add_argument("archive", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "create":
            create(Settings.from_env(), args.archive)
        else:
            restore(Settings.from_env(), args.archive)
    except (BackupError, OSError, tarfile.TarError, sqlite3.Error) as exc:
        print(f"backup failed: {exc}", file=sys.stderr)
        return 1
    print(f"{args.action} finished: {args.archive}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
