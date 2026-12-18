"""Importing an existing project into a mission, and handing the result back.

The files go to an outside website (the chat pages), so what is imported is decided here, before anything is sent:
what ``.gitignore`` hides, every file that could hold a secret, binaries, dependency folders and anything too big are
left out, and the owner is shown the list with the reason for each. The mission's own repository only ever holds the
files that were let through, so nothing excluded can reach a worker, the manager or a reviewer later.

Handing back never touches the owner's branches or working tree: the result becomes a NEW branch ``nexus/<name>`` in
the owner's repository (built with git plumbing from the commit the import started at), or a NEW folder next to a
plain folder. It never pushes anywhere.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from app.core.redact import new_secrets
from app.software_team.gitrepo import GitError, Repo, UnsafePath, safe_path

MAX_FILES = 2000
MAX_TOTAL_BYTES = 5_000_000
MAX_FILE_BYTES = 200_000
_GIT_TIMEOUT_S = 60

# Folders that are dependencies, caches or build output: never sent, at any depth.
EXCLUDED_DIRS = frozenset(
    {
        "node_modules", ".venv", "venv", "env", "__pycache__", ".git", ".hg", ".svn", ".tox", ".nox", "dist", "build",
        ".mypy_cache", ".pytest_cache", ".ruff_cache", ".idea", ".vscode", ".next", ".nuxt", "target", "vendor",
        ".gradle", ".terraform", ".cache", "coverage", ".nexus-recovery",
    }
)  # fmt: skip
# Names (case-insensitive globs) that hold or usually hold credentials.
SECRET_NAMES = (
    ".env", ".env.*", "*.env", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.ppk", "id_rsa", "id_rsa.*",
    "id_dsa", "id_ecdsa", "id_ed25519", "*.kdbx", ".netrc", "_netrc", ".npmrc", ".pypirc", ".htpasswd",
    ".git-credentials",
    "credentials", "credentials.*", "*credentials*.json", "secrets", "secrets.*", "*secret*.json", "*secrets*.y*ml",
    "settings.local.*", "local_settings.py", "ccc.txt", "service-account*.json", "*.tfstate", "*.tfvars",
)  # fmt: skip
DATABASE_SUFFIXES = (".db", ".sqlite", ".sqlite3", ".mdb", ".accdb", ".db-wal", ".db-shm", ".sqlite3-wal")
# Folders that belong to NEXUS or the owner's real data: never a source.
PROTECTED_ROOTS = ("~/.nexus", "~/.nexus-trial", "~/.ssh", "~/.gnupg", "~/.aws")


class ImportRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Excluded:
    path: str
    reason: str

    def view(self) -> dict[str, str]:
        return {"path": self.path, "reason": self.reason}


@dataclass
class ImportPlan:
    source: Path
    kind: str  # "git" | "folder"
    base: str | None  # the commit the import started at (git only)
    files: list[tuple[str, str]] = field(default_factory=list)
    excluded: list[Excluded] = field(default_factory=list)
    total_bytes: int = 0

    def summary(self) -> dict[str, Any]:
        return {
            "source": str(self.source),
            "kind": self.kind,
            "base": self.base,
            "files": len(self.files),
            "bytes": self.total_bytes,
            "excluded": [e.view() for e in self.excluded],
        }


def _git(
    args: list[str], cwd: Path | None = None, env: dict[str, str] | None = None, stdin: bytes | None = None
) -> subprocess.CompletedProcess[bytes]:
    """The only place a process starts: git with a fixed argv, no shell, a time limit."""
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["git", *args],  # noqa: S607 - git from PATH, like the repository code
        cwd=cwd,
        env={**os.environ, **(env or {})},
        input=stdin,
        capture_output=True,
        timeout=_GIT_TIMEOUT_S,
        check=False,
    )


def _run(args: list[str], cwd: Path | None = None, env: dict[str, str] | None = None) -> str:
    try:
        done = _git(args, cwd, env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ImportRefused("git_failed", f"git could not run: {exc}") from exc
    if done.returncode != 0:
        raise ImportRefused("git_failed", done.stderr.decode("utf-8", "replace").strip()[:300] or "git failed")
    return done.stdout.decode("utf-8", "replace")


def _is_protected(path: Path) -> bool:
    return any(path == r or r in path.parents for r in (Path(p).expanduser().resolve() for p in PROTECTED_ROOTS))


def _name_reason(rel: str) -> str | None:
    parts = rel.split("/")
    if any(p in EXCLUDED_DIRS for p in parts[:-1]):
        hit = next(p for p in parts[:-1] if p in EXCLUDED_DIRS)
        return f"dependency, cache or build folder ({hit})"
    name = parts[-1].lower()
    if any(fnmatchcase(name, pattern) for pattern in SECRET_NAMES):
        return "credentials or key file"
    if name.endswith(DATABASE_SUFFIXES):
        return "database file"
    return None


def _list_files(source: Path) -> tuple[str, str | None, list[str], set[str]]:
    """(kind, base commit, relative paths): tracked files of a clean repository, or the files a plain folder's own
    ``.gitignore`` files do not hide (listed through a throwaway git directory, so the folder is never written)."""
    if (source / ".git").exists():
        top = Path(_run(["rev-parse", "--show-toplevel"], cwd=source).strip()).resolve()
        if top != source:
            raise ImportRefused("not_repo_root", "Choose the root folder of the repository, not a folder inside it.")
        if _run(["status", "--porcelain", "--untracked-files=all"], cwd=source).strip():
            raise ImportRefused(
                "uncommitted_changes",
                "The project has changes that are not saved in a commit. Commit or stash them, then import again.",
            )
        base = _run(["rev-parse", "HEAD"], cwd=source).strip()
        out = _run(["ls-files", "-z"], cwd=source)
        # files that are tracked although .gitignore says to ignore them: the owner's own rule wins
        ignored = _run(["ls-files", "-z", "-c", "-i", "--exclude-standard"], cwd=source)
        return "git", base, [p for p in out.split("\0") if p], {p for p in ignored.split("\0") if p}
    with tempfile.TemporaryDirectory(prefix="nexus-import-") as tmp:
        gitdir = Path(tmp) / "g"
        _run(["init", "-q", "--bare", str(gitdir)])
        out = _run(
            ["--git-dir", str(gitdir), "--work-tree", str(source), "ls-files", "--others", "--exclude-standard", "-z"],
            cwd=source,
        )
    return "folder", None, [p for p in out.split("\0") if p], set()


def collect(
    source_path: str,
    *,
    fake_secrets: frozenset[str] = frozenset(),
    max_files: int | None = None,
    max_total_bytes: int | None = None,
    max_file_bytes: int | None = None,
) -> ImportPlan:
    """Decide what is imported. Raises ``ImportRefused`` with a clear message when the project cannot be imported at
    all (missing, protected, dirty, too big); everything else is a per-file exclusion with its reason."""
    max_files = max_files or MAX_FILES  # the module's numbers are the defaults
    max_total_bytes = max_total_bytes or MAX_TOTAL_BYTES
    max_file_bytes = max_file_bytes or MAX_FILE_BYTES
    source = Path(source_path).expanduser()
    if not source.is_dir():
        raise ImportRefused("not_a_folder", "The project folder does not exist.")
    source = source.resolve()
    if _is_protected(source):
        raise ImportRefused("protected_folder", "This folder holds NEXUS or private data and cannot be imported.")
    kind, base, names, ignored = _list_files(source)
    plan = ImportPlan(source, kind, base)
    for rel in sorted(names):
        reason = ".gitignore hides it" if rel in ignored else _name_reason(rel)
        if reason:
            plan.excluded.append(Excluded(rel, reason))
            continue
        try:
            safe_path(rel)
        except UnsafePath:
            plan.excluded.append(Excluded(rel, "path not allowed in a mission repository (hidden or unsafe name)"))
            continue
        full = source / rel
        if full.is_symlink() or not full.is_file():
            plan.excluded.append(Excluded(rel, "not a regular file"))
            continue
        size = full.stat().st_size
        if size > max_file_bytes:
            plan.excluded.append(Excluded(rel, f"too large ({size} bytes, the limit is {max_file_bytes})"))
            continue
        raw = full.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = ""
        if b"\x00" in raw or (raw and not text):
            plan.excluded.append(Excluded(rel, "binary file"))
            continue
        found = new_secrets("", text, fake_secrets)
        if found:
            plan.excluded.append(Excluded(rel, f"contains a secret (fingerprint {found[0]})"))
            continue
        plan.files.append((rel, text))
        plan.total_bytes += len(raw)
        if len(plan.files) > max_files or plan.total_bytes > max_total_bytes:
            raise ImportRefused(
                "project_too_large",
                f"The project is bigger than the import limit ({max_files} files or {max_total_bytes / 1_000_000:g} MB "
                "of text). Choose a smaller folder.",
            )
    if not plan.files:
        raise ImportRefused("nothing_to_import", "No file of this project can be imported (all were excluded).")
    return plan


def _write_files(root: Path, files: list[tuple[str, str]]) -> None:
    for rel, text in files:
        target = root / safe_path(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")


async def apply(repo: Repo, plan: ImportPlan, name: str) -> str:
    """Commit the allowed files onto the mission repository's main branch; returns that commit (the snapshot)."""
    await asyncio.to_thread(_write_files, repo.path, plan.files)
    await repo.git(["add", "-A"])
    await repo.git(["commit", "-q", "--allow-empty", "-m", f"Import {name}"])
    return (await repo.git(["rev-parse", "HEAD"])).strip()


# ---------------------------------------------------------------------------------------------- handing back
_SLUG = re.compile(r"[^a-z0-9]+")


def branch_name(title: str) -> str:
    slug = _SLUG.sub("-", title.lower()).strip("-")[:40] or "mission"
    return f"nexus/{slug}"


async def _changes(repo: Repo, snapshot: str) -> list[tuple[str, str]]:
    """(status, path) of what the mission changed since the import: A, M or D."""
    out = await repo.git(["diff", "--name-status", "--no-renames", "-z", snapshot, "main"])
    parts = [p for p in out.split("\0") if p]
    return [(parts[i], parts[i + 1]) for i in range(0, len(parts) - 1, 2)]


async def export(repo: Repo, state: dict[str, Any], title: str) -> dict[str, str]:
    """Write the mission's result back, in a new place only. Returns where it went."""
    info = state.get("import") or {}
    source = await asyncio.to_thread(lambda: Path(str(info.get("source", ""))).resolve())
    snapshot = str(info.get("snapshot", ""))
    if not info or not await asyncio.to_thread(source.is_dir) or not snapshot:
        raise ImportRefused("nothing_to_export", "This mission was not started from an imported project.")
    changes = await _changes(repo, snapshot)
    if not changes:
        raise ImportRefused("no_changes", "The mission changed no file.")
    if info.get("kind") == "git":
        return await asyncio.to_thread(_export_branch, repo, source, str(info["base"]), title, changes)
    return await asyncio.to_thread(_export_folder, repo, source, title, changes)


def _blob(repo: Repo, path: str) -> bytes:
    done = _git(["show", f"main:{safe_path(path)}"], repo.path)
    if done.returncode != 0:
        raise GitError(done.stderr.decode("utf-8", "replace")[:200])
    return done.stdout


def _export_branch(repo: Repo, source: Path, base: str, title: str, changes: list[tuple[str, str]]) -> dict[str, str]:
    branch = branch_name(title)
    if _git(["check-ref-format", "--branch", branch], source).returncode:
        raise ImportRefused("bad_branch", "The mission title cannot make a branch name.")
    if _git(["rev-parse", "-q", "--verify", f"refs/heads/{branch}"], source).returncode == 0:
        raise ImportRefused(
            "branch_exists", f"The branch {branch} already exists in your project. Nothing was written."
        )
    with tempfile.TemporaryDirectory(prefix="nexus-export-") as tmp:
        env = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}  # a private index: the owner's index is never used
        _run(["read-tree", base], cwd=source, env=env)
        for status, path in changes:
            if status == "D":
                _run(["update-index", "--force-remove", "--", path], cwd=source, env=env)
                continue
            done = _git(["hash-object", "-w", "--stdin"], source, stdin=_blob(repo, path))
            if done.returncode != 0:
                raise ImportRefused("git_failed", done.stderr.decode("utf-8", "replace")[:200])
            sha = done.stdout.decode().strip()
            _run(["update-index", "--add", "--cacheinfo", f"100644,{sha},{path}"], cwd=source, env=env)
        tree = _run(["write-tree"], cwd=source, env=env).strip()
    ident = {
        "GIT_AUTHOR_NAME": "NEXUS", "GIT_AUTHOR_EMAIL": "nexus@localhost",
        "GIT_COMMITTER_NAME": "NEXUS", "GIT_COMMITTER_EMAIL": "nexus@localhost",
    }  # fmt: skip
    commit = _run(["commit-tree", tree, "-p", base, "-m", f"NEXUS: {title}"], cwd=source, env=ident).strip()
    _run(["update-ref", f"refs/heads/{branch}", commit, ""], cwd=source)  # "" = the branch must not exist yet
    return {"kind": "branch", "branch": branch, "commit": commit, "location": str(source)}


def _export_folder(repo: Repo, source: Path, title: str, changes: list[tuple[str, str]]) -> dict[str, str]:
    target = source.parent / f"{source.name}-nexus-{branch_name(title).split('/', 1)[1]}"
    if target.exists():
        raise ImportRefused("folder_exists", f"The folder {target.name} already exists. Nothing was written.")
    shutil.copytree(source, target, symlinks=True, ignore=shutil.ignore_patterns(*EXCLUDED_DIRS))
    for status, path in changes:
        dest = target / safe_path(path)
        if status == "D":
            dest.unlink(missing_ok=True)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(_blob(repo, path))
    return {"kind": "folder", "location": str(target)}


__all__ = ["Excluded", "ImportPlan", "ImportRefused", "apply", "branch_name", "collect", "export"]
