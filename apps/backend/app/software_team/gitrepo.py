"""A local git repository owned by NEXUS for one mission.

Workers never get a shell: they return file contents, and *this module* writes them on a task branch
(in its own worktree) and commits. ``main`` is protected: it changes only through ``merge``, which the caller
runs after the owner approved. Only a fixed set of git commands is run, without a shell, with hooks and global
configuration disabled and no network access.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

MAX_FILES = 20
MAX_FILE_BYTES = 100_000
MAX_TOTAL_BYTES = 400_000
MAX_DIFF_CHARS = 40_000
_PATH_OK = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._/-]{0,199}$")
_BRANCH_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,100}$")


class GitError(Exception):
    pass


class UnsafePath(GitError):
    pass


class PathConflict(GitError):
    """The change cannot be laid out on disk: a file where a folder is needed, or a folder where a file is."""


class MergeConflict(GitError):
    def __init__(self, files: list[str]) -> None:
        super().__init__("merge conflict")
        self.files = files


@dataclass(frozen=True)
class DiffStat:
    additions: int
    deletions: int
    files: list[str]


def _ref_ok(ref: str) -> str:
    if ref != "main" and not _BRANCH_OK.match(ref):
        raise GitError("bad ref")
    return ref


_DIR = r"(?:[A-Za-z0-9_][A-Za-z0-9._-]*/){0,8}"
# Hidden configuration files that carry no secrets by themselves (the importer still scans their content).
# `.env`, keys and everything else hidden stay refused.
_HIDDEN_OK = re.compile(
    rf"^{_DIR}(?:\.gitignore|\.editorconfig|\.eslintrc(?:\.[a-z]+)?|\.eslintignore|\.prettierrc(?:\.[a-z]+)?"
    r"|\.prettierignore|\.dockerignore|\.nvmrc|\.python-version|\.flake8|\.babelrc)$"
    rf"|^{_DIR}\.github/(?:workflows/[A-Za-z0-9_][A-Za-z0-9._-]*\.ya?ml|dependabot\.ya?ml)$"
)


def safe_path(path: str) -> str:
    """A relative path inside the repository: no absolute paths, no `..`, nothing under `.git`.
    A few secret-free hidden config files (`.gitignore`, `.editorconfig`, `.github/workflows/*.yml`...) are allowed."""
    p = path.strip().replace("\\", "/")
    if _HIDDEN_OK.match(p):
        return p
    parts = p.split("/")
    if not _PATH_OK.match(p) or any(part in ("", ".", "..") or part.startswith(".git") for part in parts):
        raise UnsafePath(f"unsafe file path: {path!r}")
    return p


def _inside(root: Path, rel: str) -> Path:
    """Where ``rel`` is in a worktree. ``safe_path`` rules out absolute paths and ".."; a symbolic link committed in
    the repository must not lead a write outside either."""
    target = root
    for part in safe_path(rel).split("/"):
        target = target / part
        if target.is_symlink():
            raise UnsafePath(f"unsafe file path: {rel!r} goes through a symbolic link")
    return target


def validate_files(files: list[dict[str, str]]) -> list[tuple[str, str]]:
    if not files or len(files) > MAX_FILES:
        raise GitError(f"a change needs 1 to {MAX_FILES} files")
    out: list[tuple[str, str]] = []
    total = 0
    seen: set[str] = set()
    for f in files:
        path, content = safe_path(str(f.get("path", ""))), f.get("content")
        if not isinstance(content, str):
            raise GitError("file content must be text")
        size = len(content.encode())
        if size > MAX_FILE_BYTES or "\x00" in content:
            raise GitError(f"{path}: file too large or not text")
        total += size
        if path in seen:
            raise GitError(f"{path}: listed twice")
        seen.add(path)
        out.append((path, content))
    if total > MAX_TOTAL_BYTES:
        raise GitError("the change is too large")
    return out


class Repo:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._home = Path(tempfile.gettempdir()) / "nexus-git-home"

    def _env(self) -> dict[str, str]:
        self._home.mkdir(exist_ok=True)
        return {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(self._home),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_TERMINAL_PROMPT": "0",
            "LC_ALL": "C",
        }

    def _git_sync(self, args: list[str], cwd: Path | None = None, ok: tuple[int, ...] = (0,)) -> str:
        base = [
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "user.name=NEXUS",
            "-c",
            "user.email=nexus@localhost",
            "-c",
            "commit.gpgsign=false",
        ]
        proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [*base, *args],
            cwd=cwd or self.path,
            env=self._env(),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if proc.returncode not in ok:
            raise GitError(f"git {args[0]} failed: {proc.stderr.strip()[:300] or proc.stdout.strip()[:300]}")
        return proc.stdout

    async def git(self, args: list[str], cwd: Path | None = None, ok: tuple[int, ...] = (0,)) -> str:
        return await asyncio.to_thread(self._git_sync, args, cwd, ok)

    def _git_bytes_sync(self, args: list[str]) -> bytes:
        base = ["git", "-c", "core.hooksPath=/dev/null"]
        proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [*base, *args],
            cwd=self.path,
            env=self._env(),
            capture_output=True,
            timeout=60,
            check=False,
        )
        if proc.returncode != 0:
            raise GitError(f"git {args[0]} failed: {proc.stderr.decode(errors='replace').strip()[:300]}")
        return proc.stdout

    async def git_bytes(self, args: list[str]) -> bytes:
        """Raw output (file contents, archives): nothing is decoded, so any byte is kept as it is."""
        return await asyncio.to_thread(self._git_bytes_sync, args)

    # ------------------------------------------------------------------ lifecycle
    async def init(self, readme: str) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        await self.git(["init", "-q", "-b", "main"])
        (self.path / "README.md").write_text(readme, encoding="utf-8")
        await self.git(["add", "--", "README.md"])
        await self.git(["commit", "-q", "-m", "Initial commit"])

    async def files(self, ref: str = "main") -> list[str]:
        out = await self.git(["ls-tree", "-r", "--name-only", ref])
        return [line for line in out.splitlines() if line]

    async def read(self, path: str, ref: str = "main") -> str:
        return await self.git(["show", f"{ref}:{safe_path(path)}"])

    async def tree(self, ref: str = "main") -> list[tuple[str, int]]:
        """Every file committed on ``ref`` with its size in bytes, sorted by path. Only what git holds for that ref:
        nothing on disk outside the repository, nothing from another branch."""
        if not self.path.is_dir():
            return []
        out = await self.git(["ls-tree", "-r", "-l", "-z", ref])
        files: list[tuple[str, int]] = []
        for entry in out.split("\0"):
            if not entry:
                continue
            meta, _, name = entry.partition("\t")
            parts = meta.split()
            if len(parts) == 4 and parts[1] == "blob":
                files.append((name, int(parts[3]) if parts[3].isdigit() else 0))
        return sorted(files)

    async def read_bytes(self, path: str, ref: str = "main") -> bytes:
        return await self.git_bytes(["show", f"{_ref_ok(ref)}:{safe_path(path)}"])

    async def read_text(self, path: str, ref: str = "main") -> str | None:
        """The file as text, or None when it is not UTF-8 text (or does not exist on ``ref``)."""
        try:
            raw = await self.read_bytes(path, ref)
        except GitError:
            return None
        if b"\x00" in raw:
            return None
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return None

    async def archive_zip(self, ref: str = "main") -> bytes:
        """The whole tree of ``ref`` as a ZIP archive, straight from git."""
        return await self.git_bytes(["archive", "--format=zip", _ref_ok(ref)])

    async def head(self, ref: str = "main") -> str:
        return (await self.git(["rev-parse", ref])).strip()

    # ------------------------------------------------------------------ branches
    async def commit_branch(
        self, branch: str, files: list[tuple[str, str]], message: str, delete: list[str] | None = None
    ) -> str:
        """Create (or reset) ``branch`` from main in a private worktree, apply the changes, commit, clean up."""
        if not _BRANCH_OK.match(branch) or branch == "main":
            raise GitError("bad branch name")
        wt = Path(tempfile.mkdtemp(prefix="nexus-wt-"))
        shutil.rmtree(wt)  # git wants to create it
        await self._release_branch(branch)
        try:
            await self.git(["worktree", "add", "-q", "-B", branch, str(wt), "main"])
            for rel, content in files:
                try:
                    target = _inside(wt, rel)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(content, encoding="utf-8")
                except (NotADirectoryError, IsADirectoryError, FileExistsError) as exc:
                    raise PathConflict(
                        f"{rel}: a file and a folder would have the same name (in the repository or in this change)"
                    ) from exc
            for rel in delete or []:
                try:
                    _inside(wt, rel).unlink(missing_ok=True)
                except (NotADirectoryError, IsADirectoryError) as exc:
                    raise PathConflict(f"{rel}: cannot be deleted, it is a folder or lies under a file") from exc
            await self.git(["add", "--all", "--force"], cwd=wt)
            subject = message.strip().replace("\n", " ")[:120].lstrip("-") or "change"
            await self.git(["commit", "-q", "-m", subject], cwd=wt, ok=(0, 1))
            return (await self.git(["rev-parse", "HEAD"], cwd=wt)).strip()
        finally:
            await self.git(["worktree", "remove", "--force", str(wt)], ok=(0, 128))
            shutil.rmtree(wt, ignore_errors=True)

    async def _release_branch(self, branch: str) -> None:
        """A process killed in the middle of ``commit_branch`` leaves its worktree registered, and git then refuses to
        check the branch out again. Only NEXUS makes worktrees in this repository, so such a leftover is removed."""
        await self.git(["worktree", "prune"])
        out = await self.git(["worktree", "list", "--porcelain"])
        main = str(self.path.resolve())
        for block in out.split("\n\n"):
            lines = dict(line.split(" ", 1) for line in block.splitlines() if " " in line)
            where = lines.get("worktree")
            if where and where != main and lines.get("branch") == f"refs/heads/{branch}":
                await self.git(["worktree", "remove", "--force", where], ok=(0, 128))
        await self.git(["worktree", "prune"])

    async def stat(self, branch: str, base: str = "main") -> DiffStat:
        out = await self.git(["diff", "--numstat", f"{base}...{branch}"])
        adds = dels = 0
        names: list[str] = []
        for line in out.splitlines():
            a, d, name = line.split("\t", 2)
            adds += int(a) if a.isdigit() else 0
            dels += int(d) if d.isdigit() else 0
            names.append(name)
        return DiffStat(adds, dels, names)

    async def diff(self, branch: str, base: str = "main") -> str:
        text = await self.git(["diff", f"{base}...{branch}"])
        return text if len(text) <= MAX_DIFF_CHARS else text[:MAX_DIFF_CHARS] + "\n… (diff shortened)\n"

    # ------------------------------------------------------------------ the protected branch
    async def merge(self, branch: str, message: str) -> str:
        """Merge into main (no fast-forward). On a conflict the merge is aborted and ``MergeConflict`` is raised."""
        try:
            await self.git(["merge", "--no-ff", "-q", "-m", message.replace("\n", " ")[:200], branch])
        except GitError as exc:
            conflicted = (await self.git(["diff", "--name-only", "--diff-filter=U"], ok=(0, 128))).split()
            await self.git(["merge", "--abort"], ok=(0, 128))
            if conflicted:
                raise MergeConflict(conflicted) from exc
            raise
        return await self.head("main")

    async def is_merged(self, branch: str, base: str = "main") -> bool:
        """True when everything on ``branch`` is already in ``base`` (a missing branch is not merged)."""
        out = await self.git(["branch", "--merged", base, "--list", branch])
        return branch in out.replace("*", "").split()

    async def conflicts(self, branch: str, base: str = "main") -> list[str]:
        """The files that would conflict if ``branch`` were merged into ``base`` now. Changes nothing (a dry run)."""
        out = await self.git(["merge-tree", "--write-tree", "--name-only", base, branch], ok=(0, 1))
        lines = out.splitlines()
        names: list[str] = []
        for line in lines[1:]:  # line 0 is the tree id
            if not line.strip():
                break  # a blank line ends the file names; informational messages follow
            names.append(line.strip())
        return names

    async def merged_tree(self, branch: str, base: str = "main") -> str | None:
        """The tree a merge of ``branch`` into ``base`` would produce now (None: it conflicts). Changes nothing."""
        lines = (await self.git(["merge-tree", "--write-tree", "--name-only", base, branch], ok=(0, 1))).splitlines()
        return lines[0] if lines and not await self.conflicts(branch, base) else None

    async def behind(self, branch: str, base: str = "main") -> bool:
        """True when ``base`` has commits ``branch`` was not made from."""
        return bool((await self.git(["rev-list", "--max-count=1", f"{branch}..{base}"])).strip())

    async def merge_diff(self, sha: str) -> str:
        """The change a merge commit brought into main (used after its branch was deleted)."""
        text = await self.git(["diff", f"{sha}^1", sha])
        return text if len(text) <= MAX_DIFF_CHARS else text[:MAX_DIFF_CHARS] + "\n… (diff shortened)\n"

    async def delete_branch(self, branch: str) -> None:
        await self.git(["branch", "-D", branch], ok=(0, 1))

    async def log(self, limit: int = 20) -> list[str]:
        out = await self.git(["log", f"-{limit}", "--pretty=%h %s"])
        return out.splitlines()
