from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from app.connections.base import ChatMessage, GenerationRequest
from app.connections.demo import DemoConnection
from app.software_team.gitrepo import GitError, MergeConflict, Repo, UnsafePath, safe_path, validate_files
from app.workforce import prompts as P
from app.workforce.plan import (
    PlanError,
    contract_warning,
    extract_json,
    find_cycle,
    parse_planner_reply,
    validate_tasks,
)

ROLES = {"coder", "frontend", "backend", "reviewer"}


def t(
    key: str, role: str = "coder", deps: list[str] | None = None, title: str = "", desc: str = ""
) -> dict[str, object]:
    return {"id": key, "title": title or f"Task {key}", "description": desc, "role": role, "depends_on": deps or []}


# ----------------------------------------------------------------------------- plan validation
def test_valid_plan_with_parallel_tasks() -> None:
    tasks, warnings = validate_tasks([t("a"), t("b"), t("c", deps=["a", "b"])], ROLES)
    assert [x.key for x in tasks] == ["a", "b", "c"] and tasks[2].depends_on == ["a", "b"] and warnings == []


@pytest.mark.parametrize(
    ("plan", "fragment"),
    [
        ([t("a", deps=["b"]), t("b", deps=["a"])], "cycle"),
        ([t("a", deps=["b"]), t("b", deps=["c"]), t("c", deps=["a"])], "cycle"),
        ([t("a", deps=["a"])], "itself"),
        ([t("a", deps=["zz"])], "unknown task"),
        ([t("a"), t("a")], "duplicate"),
        ([t("a", role="ghost")], "no team member has the role"),
        ([{"id": "bad id", "title": "x", "role": "coder"}], "bad id"),
        ([{"id": "a", "title": "", "role": "coder"}], "title"),
        ([], "non-empty"),
        ("not a list", "non-empty"),
    ],
)
def test_invalid_plans_are_rejected_with_a_reason(plan: object, fragment: str) -> None:
    with pytest.raises(PlanError) as err:
        validate_tasks(plan, ROLES)
    assert fragment in " ".join(err.value.problems)


def test_too_many_tasks_and_existing_keys_for_replans() -> None:
    with pytest.raises(PlanError, match="too many"):
        validate_tasks([t(f"t{i}") for i in range(25)], ROLES)
    tasks, _ = validate_tasks([t("r1", deps=["t1"])], ROLES, existing={"t1"})  # a replan may depend on finished tasks
    assert tasks[0].depends_on == ["t1"]
    with pytest.raises(PlanError, match="duplicate"):
        validate_tasks([t("t1")], ROLES, existing={"t1"})


def test_find_cycle_reports_only_the_cycle() -> None:
    assert find_cycle({"a": [], "b": ["a"], "c": ["b"]}) is None
    assert find_cycle({"a": ["c"], "b": [], "c": ["a"], "d": ["b"]}) == ["a", "c"]


def test_missing_shared_contract_warning() -> None:
    front, back = t("f", "frontend", title="React screen"), t("b", "backend", title="REST endpoint")
    assert validate_tasks([front, back], ROLES)[1] == ["missing_shared_contract"]
    assert validate_tasks([front, back, t("c", "coder", title="Define the API contract")], ROLES)[1] == []
    assert (
        validate_tasks([front, {**back, "depends_on": ["f"]}], ROLES)[1] == []
    )  # one depends on the other: they are connected
    assert not contract_warning(
        validate_tasks([t("x", "backend", title="API")], ROLES)[0]
    )  # only one side: nothing to agree on


def test_clarification_and_json_extraction() -> None:
    question, tasks, _ = parse_planner_reply('Sure!\n```json\n{"clarification": "Which language?"}\n```', ROLES)
    assert question == "Which language?" and tasks == []
    assert extract_json('prefix {"a": [1, 2]} suffix') == {"a": [1, 2]}
    for bad in ("no json here", "[1, 2"):
        with pytest.raises(ValueError):
            extract_json(bad)
    with pytest.raises(PlanError, match="not valid JSON"):
        parse_planner_reply("I will plan it later", ROLES)
    with pytest.raises(PlanError, match="object"):
        parse_planner_reply("[1]", ROLES)


# ----------------------------------------------------------------------------- git layer
@pytest.mark.parametrize(
    "bad",
    [
        "../x",
        "/etc/passwd",
        ".git/config",
        "a/../../b",
        ".github/x",
        "a b",
        "",
        "a//b",
        "./a",
        "a\\..\\b",
        "x" * 300,
        ".gitignore",
    ],
)
def test_unsafe_paths_are_refused(bad: str) -> None:
    with pytest.raises(UnsafePath):
        safe_path(bad)


def test_safe_paths_pass() -> None:
    for ok in ("a.py", "src/main.py", "docs/README.md", "tests/test_x.py", "a-b_c.d/e.txt"):
        assert safe_path(ok) == ok


def test_file_validation_limits() -> None:
    assert validate_files([{"path": "a.txt", "content": "x"}]) == [("a.txt", "x")]
    for bad in (
        [],
        [{"path": "a", "content": 1}],
        [{"path": "a", "content": "x"}] * 2,
        [{"path": "a", "content": "x\x00y"}],
        [{"path": f"f{i}", "content": "x"} for i in range(21)],
        [{"path": "a", "content": "x" * 100_001}],
    ):
        with pytest.raises(GitError):
            validate_files(bad)  # type: ignore[arg-type]


async def test_branches_merge_into_the_protected_main(tmp_path: Path) -> None:
    repo = Repo(tmp_path / "r")
    await repo.init("# project\n")
    assert await repo.files() == ["README.md"]
    await repo.commit_branch("task/a", validate_files([{"path": "a.py", "content": "print(1)\n"}]), "add a")
    await repo.commit_branch("task/b", validate_files([{"path": "b.py", "content": "print(2)\n"}]), "add b")
    assert await repo.files() == ["README.md"]  # nothing reached main yet
    stat = await repo.stat("task/a")
    assert (stat.additions, stat.deletions, stat.files) == (1, 0, ["a.py"])
    assert "+print(1)" in await repo.diff("task/a")
    sha_a = await repo.merge("task/a", "merge a")
    await repo.merge("task/b", "merge b")
    assert sorted(await repo.files()) == ["README.md", "a.py", "b.py"]
    assert "+print(1)" in await repo.merge_diff(sha_a)
    assert any("merge b" in line for line in await repo.log())
    await repo.delete_branch("task/a")


async def test_conflicting_merge_is_aborted_and_reported(tmp_path: Path) -> None:
    repo = Repo(tmp_path / "r")
    await repo.init("# project\n")
    await repo.commit_branch("task/a", [("shared.txt", "A\n")], "a")
    await repo.commit_branch("task/b", [("shared.txt", "B\n")], "b")
    await repo.merge("task/a", "merge a")
    head = await repo.head()
    with pytest.raises(MergeConflict) as err:
        await repo.merge("task/b", "merge b")
    assert err.value.files == ["shared.txt"]
    assert await repo.head() == head and await repo.read("shared.txt") == "A\n"  # main is untouched and clean


async def test_a_branch_cannot_be_main_and_commands_ignore_hostile_config(tmp_path: Path) -> None:
    repo = Repo(tmp_path / "r")
    await repo.init("# p\n")
    with pytest.raises(GitError):
        await repo.commit_branch("main", [("a.txt", "x")], "x")
    for bad in ("-bad", "a b", "../x"):
        with pytest.raises(GitError):
            await repo.commit_branch(bad, [("a.txt", "x")], "x")
    # A commit message that looks like an option is neutralised.
    await repo.commit_branch("task/x", [("a.txt", "x")], "--amend")
    assert (await repo.log(1))[0].endswith("Initial commit")


async def test_hooks_never_run(tmp_path: Path) -> None:
    repo = Repo(tmp_path / "r")
    await repo.init("# p\n")
    hook = repo.path / ".git" / "hooks" / "pre-commit"
    marker = tmp_path / "ran"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)
    await repo.commit_branch("task/h", [("a.txt", "x")], "h")
    assert not marker.exists()


# ----------------------------------------------------------------------------- demo model
async def ask(prompt: str, delay: int = 0) -> str:
    return (
        await DemoConnection("d", delay).generate(
            GenerationRequest(messages=[ChatMessage(role="user", content=prompt)])
        )
    ).content


async def test_demo_model_is_honest_about_itself() -> None:
    caps = await DemoConnection("d").capabilities()
    assert (
        caps.native_tool_calling == "unsupported"
        and caps.usage_reporting == "unsupported"
        and caps.agent_mode == "unsupported"
    )
    assert (await DemoConnection("d").health()).detail == "demo"
    result = await DemoConnection("d", 0).generate(GenerationRequest(messages=[ChatMessage(role="user", content="hi")]))
    assert result.usage is None and result.model == "demo"


async def test_demo_roles_follow_the_prompt_contract() -> None:
    team = [("coder", ["python"])]
    plan = json.loads(await ask(P.planner_prompt("Build a thing", [], team, 10)))
    assert [x["id"] for x in plan["tasks"]] == ["t1", "t2", "t3"] and plan["tasks"][2]["depends_on"] == ["t1", "t2"]
    assert "clarification" in json.loads(await ask(P.planner_prompt("Do it [ambiguous]", [], team, 10)))
    answered = await ask(P.planner_prompt("Do it [ambiguous]", [{"question": "q", "answer": "Python"}], team, 10))
    assert "tasks" in json.loads(answered)
    work = json.loads(await ask(P.worker_prompt("o", "t1", "Write the core module", "", 1, [], None)))
    assert work["files"][0]["path"] == "src/write_the_core_module.py"
    assert (
        await ask(P.worker_prompt("o", "t2", "Write the tests [fail-always]", "", 3, [], None))
        == "I am sorry, I could not complete this task."
    )
    assert json.loads(await ask(P.reviewer_prompt(1, "Fine", "", "diff")))["verdict"] == "approve"
    replan = json.loads(
        await ask(P.replan_prompt("o", ("t2", "Write the tests [fail-always]", "coder", "x"), ["t1"], team))
    )
    assert replan["replacements"][0]["title"] == "Write the tests (simplified)"


async def test_demo_chat_and_streaming() -> None:
    d = DemoConnection("d", 0)
    chunks = [
        c.text
        async for c in d.stream(GenerationRequest(messages=[ChatMessage(role="user", content="hello there")]))
        if c.text
    ]
    assert "".join(chunks) == "Demo reply to: hello there" and all(len(c) <= 24 for c in chunks)
    start = asyncio.get_event_loop().time()
    await ask("hello", delay=30)
    assert asyncio.get_event_loop().time() - start >= 0.03
