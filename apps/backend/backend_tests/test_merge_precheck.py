from __future__ import annotations

from pathlib import Path

from app.software_team.gitrepo import Repo


async def test_a_clean_branch_has_no_conflicts_and_nothing_changes(tmp_path: Path) -> None:
    repo = Repo(tmp_path / "r")
    await repo.init("# readme\n")
    await repo.commit_branch("task/a", [("a.txt", "one\n")], "add a")
    before = await repo.head("main")
    assert await repo.conflicts("task/a") == []
    assert await repo.head("main") == before  # a dry run


async def test_two_branches_that_change_the_same_file_conflict_after_the_first_merges(tmp_path: Path) -> None:
    repo = Repo(tmp_path / "r")
    await repo.init("# readme\n")
    await repo.commit_branch("task/a", [("shared.txt", "from a\n")], "a")
    await repo.commit_branch("task/b", [("shared.txt", "from b\n")], "b")
    assert await repo.conflicts("task/b") == []  # main has not moved yet
    await repo.merge("task/a", "merge a")
    assert await repo.conflicts("task/b") == ["shared.txt"]


async def test_different_files_do_not_conflict(tmp_path: Path) -> None:
    repo = Repo(tmp_path / "r")
    await repo.init("# readme\n")
    await repo.commit_branch("task/a", [("a.txt", "a\n")], "a")
    await repo.commit_branch("task/b", [("b.txt", "b\n")], "b")
    await repo.merge("task/a", "merge a")
    assert await repo.conflicts("task/b") == []
