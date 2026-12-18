# ruff: noqa: S603, S607
"""Importing an existing project: what may leave the machine is decided first, the owner's repository is never
touched, and the result comes back only as a new branch (or a new folder)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from app.software_team import importer
from app.software_team.gitrepo import Repo
from app.software_team.importer import ImportRefused, collect

FAKE_KEY = "sk-" + "a1b2c3d4e5f6g7h8i9j0k1l2"  # shaped like a key, but made up for this test


def git(cwd: Path, *args: str) -> str:
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    done = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True, env={**__import__("os").environ, **env}
    )
    return done.stdout


def project(root: Path, *, commit: bool = True) -> Path:
    root.mkdir(parents=True)
    (root / "app.py").write_text("def hello():\n    return 'hi'\n")
    (root / "README.md").write_text("# demo\n")
    (root / ".env").write_text(f"API_KEY={FAKE_KEY}\n")
    (root / "key.pem").write_text("-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n")
    (root / "data.sqlite3").write_bytes(b"SQLite format 3\x00" + b"\x00" * 50)
    (root / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
    (root / "config.py").write_text(f'TOKEN = "{FAKE_KEY}"\n')
    (root / "node_modules").mkdir()
    (root / "node_modules" / "x.js").write_text("x\n")
    (root / ".gitignore").write_text("ignored.txt\n")
    (root / "ignored.txt").write_text("hidden by .gitignore\n")
    git(root, "init", "-q", "-b", "main")
    if commit:
        git(root, "add", "-A", "-f")  # even the files that must not be imported are committed in this project
        git(root, "commit", "-q", "-m", "start")
    return root


def reasons(plan: importer.ImportPlan) -> dict[str, str]:
    return {e.path: e.reason for e in plan.excluded}


def test_what_may_leave_the_machine_is_decided_before_anything_is_sent(tmp_path: Path) -> None:
    plan = collect(str(project(tmp_path / "p")))
    names = [p for p, _ in plan.files]
    assert sorted(names) == [".gitignore", "README.md", "app.py"]  # .gitignore is on the allow-list of hidden files
    why = reasons(plan)
    assert ".gitignore" not in why and "gitignore" in why["ignored.txt"]
    assert "credentials" in why[".env"] and "credentials" in why["key.pem"]
    assert "database" in why["data.sqlite3"] and "binary" in why["logo.png"]
    assert "dependency" in why["node_modules/x.js"]
    assert "secret" in why["config.py"] and FAKE_KEY not in why["config.py"]  # named by fingerprint, never shown
    assert all(FAKE_KEY not in text for _, text in plan.files)
    assert plan.base == git(tmp_path / "p", "rev-parse", "HEAD").strip() and plan.kind == "git"


def test_a_project_with_unsaved_changes_is_refused(tmp_path: Path) -> None:
    root = project(tmp_path / "p")
    (root / "app.py").write_text("changed\n")
    with pytest.raises(ImportRefused) as refused:
        collect(str(root))
    assert refused.value.code == "uncommitted_changes"
    (root / "app.py").write_text("def hello():\n    return 'hi'\n")
    (root / "new.py").write_text("untracked\n")
    with pytest.raises(ImportRefused) as again:
        collect(str(root))
    assert again.value.code == "uncommitted_changes"


def test_a_plain_folder_respects_its_gitignore_and_is_not_written_to(tmp_path: Path) -> None:
    root = project(tmp_path / "p", commit=False)
    shutil.rmtree(root / ".git")
    before = sorted(p.name for p in root.iterdir())
    plan = collect(str(root))
    assert plan.kind == "folder" and plan.base is None
    assert "ignored.txt" not in [p for p, _ in plan.files] and "app.py" in [p for p, _ in plan.files]
    assert sorted(p.name for p in root.iterdir()) == before  # no .git was left behind


def test_too_big_missing_and_protected_projects_are_refused_clearly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = project(tmp_path / "p")
    monkeypatch.setattr(importer, "MAX_FILES", 1)
    with pytest.raises(ImportRefused) as big:
        collect(str(root))
    assert big.value.code == "project_too_large" and "limit" in big.value.message
    with pytest.raises(ImportRefused) as missing:
        collect(str(tmp_path / "nope"))
    assert missing.value.code == "not_a_folder"
    monkeypatch.setattr(importer, "PROTECTED_ROOTS", (str(root),))
    with pytest.raises(ImportRefused) as protected:
        collect(str(root))
    assert protected.value.code == "protected_folder"


async def imported(tmp_path: Path) -> tuple[Path, Repo, dict[str, object]]:
    root = project(tmp_path / "p")
    plan = collect(str(root))
    repo = Repo(tmp_path / "mission")
    await repo.init("# mission\n")
    snapshot = await importer.apply(repo, plan, "demo")
    state = {"import": {**plan.summary(), "snapshot": snapshot}}
    assert sorted(await repo.files("main")) == [".gitignore", "README.md", "app.py"]  # nothing excluded is in it
    return root, repo, state


async def change(repo: Repo) -> None:
    await repo.commit_branch(
        "task/x",
        [("app.py", "def hello():\n    return 'hello'\n"), ("new.py", "x = 1\n")],
        "work",
        delete=["README.md"],
    )
    await repo.merge("task/x", "merge")


async def test_the_result_comes_back_as_a_new_branch_and_nothing_else_moves(tmp_path: Path) -> None:
    root, repo, state = await imported(tmp_path)
    head, status = git(root, "rev-parse", "HEAD"), git(root, "status", "--porcelain")
    branches = git(root, "branch", "--format=%(refname:short)")
    await change(repo)
    out = await importer.export(repo, state, "Add hello")
    assert out["branch"] == "nexus/add-hello"
    assert git(root, "rev-parse", "HEAD") == head and git(root, "status", "--porcelain") == status  # untouched
    assert git(root, "branch", "--format=%(refname:short)").split() == sorted([*branches.split(), "nexus/add-hello"])
    assert git(root, "show", "nexus/add-hello:app.py") == "def hello():\n    return 'hello'\n"
    assert git(root, "show", "nexus/add-hello:new.py") == "x = 1\n"
    assert "README.md" not in git(root, "ls-tree", "-r", "--name-only", "nexus/add-hello")  # the deletion
    assert git(root, "rev-parse", "nexus/add-hello~1").strip() == head.strip()  # built on the starting commit
    assert git(root, "show", "nexus/add-hello:.env").startswith("API_KEY=")  # excluded files stay exactly as they were
    assert (root / "app.py").read_text() == "def hello():\n    return 'hi'\n"  # the working tree is the owner's own


async def test_an_existing_branch_is_never_overwritten_and_nothing_is_pushed(tmp_path: Path) -> None:
    root, repo, state = await imported(tmp_path)
    await change(repo)
    await importer.export(repo, state, "Add hello")
    with pytest.raises(ImportRefused) as again:
        await importer.export(repo, state, "Add hello")
    assert again.value.code == "branch_exists"
    assert git(root, "remote").strip() == ""  # there is no remote to push to, and the exporter never pushes


async def test_a_plain_folder_gets_a_new_folder_and_stays_as_it_was(tmp_path: Path) -> None:
    root = project(tmp_path / "p", commit=False)
    shutil.rmtree(root / ".git")
    plan = collect(str(root))
    repo = Repo(tmp_path / "mission")
    await repo.init("# mission\n")
    state = {"import": {**plan.summary(), "snapshot": await importer.apply(repo, plan, "demo")}}
    await change(repo)
    out = await importer.export(repo, state, "Add hello")
    target = Path(out["location"])
    assert target != root and (target / "new.py").read_text() == "x = 1\n" and not (target / "README.md").exists()
    assert (root / "app.py").read_text() == "def hello():\n    return 'hi'\n" and (root / "README.md").exists()


def test_secret_free_hidden_config_files_pass_after_the_scan_and_the_rest_stay_out(tmp_path: Path) -> None:
    root = project(tmp_path / "p", commit=False)
    shutil.rmtree(root / ".git")  # a plain folder: its own .gitignore decides what is hidden
    (root / ".editorconfig").write_text("root = true\n")
    (root / ".eslintrc.json").write_text(f'{{"token": "{FAKE_KEY}"}}\n')  # a config that holds a secret
    (root / ".prettierrc").write_text("{}\n")
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "ci.yml").write_text("on: push\n")
    (root / ".env.local").write_text(f"K={FAKE_KEY}\n")
    (root / ".secret-notes").write_text("private\n")
    plan = collect(str(root))
    names = {p for p, _ in plan.files}
    assert {".editorconfig", ".prettierrc", ".github/workflows/ci.yml", ".gitignore"} <= names
    why = reasons(plan)
    assert "secret" in why[".eslintrc.json"] and ".eslintrc.json" not in names  # scanned first
    assert ".env" not in names and ".env.local" not in names and ".secret-notes" not in names
    assert "credentials" in why[".env.local"] and "hidden" in why[".secret-notes"]


def test_the_import_limits_can_be_set_by_the_caller(tmp_path: Path) -> None:
    root = project(tmp_path / "p")
    with pytest.raises(ImportRefused) as big:
        collect(str(root), max_files=1)
    assert big.value.code == "project_too_large" and "1 files" in big.value.message
    small = collect(str(root), max_file_bytes=15)  # app.py is 40 bytes: left out with the limit named
    assert "limit is 15" in reasons(small)["app.py"]
