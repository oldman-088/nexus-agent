"""The host copy of a workspace: regular files and folders only.

The sandbox's file system is untrusted. Whatever comes out of it is unpacked member by member: links, devices and
paths that leave the folder are dropped, and size and count are bounded. Host programs never run on these files
(in particular, git never runs on the host against a repository that came from a sandbox).
"""

from __future__ import annotations

import io
import shutil
import tarfile
from pathlib import Path, PurePosixPath
from typing import IO

MAX_FILES = 5000
MAX_BYTES = 160 * 1024 * 1024


class MirrorError(Exception):
    pass


def safe_relative(path: str) -> PurePosixPath:
    """A path inside the workspace. Absolute paths, ``..`` and empty names are refused."""
    text = path.strip()
    if text.startswith("/workspace/"):
        text = text[len("/workspace/") :]
    p = PurePosixPath(text)
    if not text or p.is_absolute() or "\\" in text or "\0" in text or any(x in ("..", "") for x in p.parts):
        raise MirrorError(f"That is not a path inside the workspace: {path!r}")
    if not p.parts:
        raise MirrorError("A file name is needed.")
    return p


def unpack(stream: IO[bytes], destination: Path) -> int:
    """Replace ``destination`` with the regular files of the tar stream. Returns the number of files."""
    staging = destination.with_name(destination.name + ".new")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, mode=0o700)
    files = total = 0
    try:
        with tarfile.open(fileobj=stream, mode="r|") as tar:
            for member in tar:
                if member.name in (".", "./"):
                    continue
                if not (member.isreg() or member.isdir()) or member.issparse():
                    continue
                relative = safe_relative(member.name.removeprefix("./"))
                target = staging.joinpath(*relative.parts)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                files += 1
                total += member.size
                if files > MAX_FILES or total > MAX_BYTES:
                    raise MirrorError("The workspace is too large to keep.")
                source = tar.extractfile(member)
                if source is None:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("wb") as out:
                    shutil.copyfileobj(source, out)
                target.chmod(0o700 if member.mode & 0o100 else 0o600)
    except (tarfile.TarError, OSError, MirrorError) as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise MirrorError(str(exc)) from exc
    shutil.rmtree(destination, ignore_errors=True)
    staging.rename(destination)
    return files


def pack(source: Path) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for path in sorted(source.rglob("*")):
            if path.is_symlink() or not (path.is_file() or path.is_dir()):
                continue
            tar.add(path, arcname=str(path.relative_to(source)), recursive=False)
    return buffer.getvalue()


def listing(root: Path, limit: int = 1000) -> list[dict[str, object]]:
    """Files of the mirror (git internals hidden)."""
    out: list[dict[str, object]] = []
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if relative.parts[0] == ".git" or path.is_symlink() or not path.is_file():
            continue
        out.append({"path": relative.as_posix(), "size": path.stat().st_size})
        if len(out) >= limit:
            break
    return out


def read(root: Path, path: str, limit: int = 200_000) -> tuple[bytes, int]:
    """(first ``limit`` bytes, full size) of a mirrored file."""
    relative = safe_relative(path)
    target = root.joinpath(*relative.parts)
    if target.is_symlink() or not target.is_file() or not target.resolve().is_relative_to(root.resolve()):
        raise MirrorError("No such file in the workspace.")
    with target.open("rb") as handle:
        return handle.read(limit), target.stat().st_size
