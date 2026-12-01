#!/usr/bin/env python3
"""Backup and restore of NEXUS state (from AATM's backup.sh / restore.sh). Standard library only.

    python3 scripts/backup.py create [--out DIR] [--with-profiles]
    python3 scripts/backup.py list   [--out DIR]
    python3 scripts/backup.py restore FILE [--force]

What is saved: the backend state folder (database, encryption key) and the bridge state folder (devices, terms,
profile list, API token). SQLite databases are copied with SQLite's own backup call, so the copy is consistent
even while the program runs. The browser profile folders (cookies, saved sign-ins, Tampermonkey; large) are left
out unless ``--with-profiles`` is given. The archive is private to you (mode 0600). Restore refuses absolute
paths and ``..`` in the archive and will not overwrite a non-empty state folder without ``--force``.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import tarfile
import tempfile
import time
from pathlib import Path

HOME = Path.home()
BACKEND = Path(os.environ.get("NEXUS_BACKEND_STATE_DIR", HOME / ".nexus" / "backend")).expanduser()
BRIDGE = Path(os.environ.get("NEXUS_BRIDGE_STATE_DIR", HOME / ".nexus" / "bridge")).expanduser()
DEFAULT_OUT = HOME / ".nexus" / "backups"
AREAS = {"backend": BACKEND, "bridge": BRIDGE}


def _sqlite_copy(src: Path, dst: Path) -> None:
    with sqlite3.connect(f"file:{src}?mode=ro", uri=True) as source, sqlite3.connect(dst) as target:
        source.backup(target)


def create(out: Path, with_profiles: bool) -> Path:
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = out / f"nexus-backup-{time.strftime('%Y%m%d-%H%M%S')}.tar.gz"
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with (
        os.fdopen(fd, "wb") as raw,
        tarfile.open(fileobj=raw, mode="w:gz") as tar,
        tempfile.TemporaryDirectory() as tmp,
    ):
        for label, root in AREAS.items():
            if not root.is_dir():
                continue
            for path in sorted(root.rglob("*")):
                rel = path.relative_to(root)
                if not with_profiles and rel.parts and rel.parts[0] == "profiles":
                    continue
                if path.is_symlink() or not path.is_file():
                    continue
                if path.name.endswith(("-wal", "-shm")):
                    continue  # the consistent copy below already contains them
                arc = f"{label}/{rel.as_posix()}"
                if path.suffix == ".db":
                    copy = Path(tmp) / f"{label}-{path.name}"
                    _sqlite_copy(path, copy)
                    tar.add(copy, arcname=arc)
                else:
                    tar.add(path, arcname=arc)
    return name


def _safe_members(tar: tarfile.TarFile) -> list[tarfile.TarInfo]:
    members = []
    for m in tar.getmembers():
        parts = Path(m.name).parts
        if (
            m.name.startswith("/")
            or ".." in parts
            or not parts
            or parts[0] not in AREAS
            or not (m.isfile() or m.isdir())
        ):
            raise SystemExit(f"refusing an unsafe or unknown entry in the archive: {m.name!r}")
        members.append(m)
    return members


def restore(archive: Path, force: bool) -> None:
    with tarfile.open(archive, "r:gz") as tar:
        members = _safe_members(tar)
        for label, root in AREAS.items():
            if (
                any(Path(m.name).parts[0] == label for m in members)
                and root.exists()
                and any(root.iterdir())
                and not force
            ):
                raise SystemExit(f"{root} is not empty. Stop NEXUS and run again with --force to replace its files.")
        for m in members:
            label, *rest = Path(m.name).parts
            target = AREAS[label].joinpath(*rest)
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True, mode=0o700)
                continue
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            src = tar.extractfile(m)
            if src is None:
                continue
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as dst:
                dst.write(src.read())
            os.chmod(target, 0o600)  # a file that already existed keeps its old mode otherwise
        for label in AREAS:  # a leftover write-ahead log would not match the restored database
            for stale in AREAS[label].glob("*.db-wal"):
                stale.unlink()
            for stale in AREAS[label].glob("*.db-shm"):
                stale.unlink()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create")
    c.add_argument("--out", type=Path, default=DEFAULT_OUT)
    c.add_argument("--with-profiles", action="store_true")
    ls = sub.add_parser("list")
    ls.add_argument("--out", type=Path, default=DEFAULT_OUT)
    r = sub.add_parser("restore")
    r.add_argument("file", type=Path)
    r.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if a.cmd == "create":
        print(create(a.out, a.with_profiles))
    elif a.cmd == "list":
        for f in sorted(a.out.glob("nexus-backup-*.tar.gz")):
            print(f"{f.name}\t{f.stat().st_size // 1024} KB")
    else:
        restore(a.file, a.force)
        print("restored")
    return 0


if __name__ == "__main__":
    sys.exit(main())
