"""A worker gets the files that matter, inside what its connection can take, and a repeated request is the same one.

MOCK models only (the scripted demo model). Git repositories are real, in a temporary folder."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.connections import limits
from app.connections.base import GenerationRequest
from app.connections.demo import DemoConnection
from app.db.models import ProviderConnection
from app.software_team.gitrepo import Repo
from app.workforce import briefing
from app.workforce import context as wf_context
from app.workforce import prompts as P

from .conftest import Env, owner_org_id
from .team_helpers import drive, make_team, new_mission
from .test_mission_recovery import CORE, DONE, Provider, check, start, until


async def repo_with(tmp_path: Path, merged: dict[str, str]) -> Repo:
    repo = Repo(tmp_path / "m")
    await repo.init("# Project\n")
    await repo.commit_branch("task/a", list(merged.items()), "merged work")
    await repo.merge("task/a", "merge a")
    return repo


# ---------------------------------------------------------------- which files
async def test_only_files_that_matter_to_the_task_are_shown_in_full(tmp_path: Path) -> None:
    repo = await repo_with(
        tmp_path,
        {
            "src/billing.py": "BILLING = 1\n",
            "src/unrelated.py": "SECRET_OTHER = 2\n",
            "docs/notes.md": "NOTES = 3\n",
            "pyproject.toml": "[project]\nname = 'x'\n",
            "src/auth/login.py": "LOGIN = 4\n",
        },
    )
    text = await briefing.worker_context(repo, [], "Add a discount to billing and fix src/auth/login.py")
    assert "BILLING = 1" in text and "LOGIN = 4" in text  # named by file stem, and by full path
    assert "[project]" in text  # the build manifest says how the project is made
    assert "SECRET_OTHER" not in text and "NOTES = 3" not in text  # nobody asked for them
    assert "The other files of the repository are not shown" in text


async def test_what_a_dependency_delivered_comes_first_even_if_the_task_does_not_name_it(tmp_path: Path) -> None:
    repo = await repo_with(tmp_path, {"b_named.py": "NAMED = 1\n", "z_dep.py": "DEP = 2\n", "other.py": "OTHER = 3\n"})
    dep = briefing.DependencyOutput("t1", "Dep", "made z_dep", ["z_dep.py"])
    text = await briefing.worker_context(repo, [dep], "extend b_named.py")
    assert text.index("FILE: z_dep.py") < text.index("FILE: b_named.py")
    assert "OTHER = 3" not in text


async def test_a_name_inside_another_word_is_not_a_mention() -> None:
    paths = ["src/core.py", "src/score.py", "app.py", "src/a.py"]
    assert briefing.mentioned(paths, "Write the core module") == ["src/core.py"]
    assert briefing.mentioned(paths, "improve the scoreboard") == []  # "score" is not a whole word of "scoreboard"
    assert briefing.mentioned(paths, "see APP.PY") == ["app.py"]
    assert briefing.mentioned(paths, "a") == []  # a one-letter stem never matches by itself


async def test_review_feedback_that_names_a_file_brings_it_in(tmp_path: Path) -> None:
    repo = await repo_with(tmp_path, {"src/parser.py": "PARSER = 1\n", "src/other.py": "OTHER = 2\n"})
    plain = await briefing.worker_context(repo, [], "Write the thing")
    fixed = await briefing.worker_context(repo, [], "Write the thing\nReview feedback: parser.py drops the last line")
    assert "PARSER = 1" not in plain and "PARSER = 1" in fixed


# ---------------------------------------------------------------- how much
async def test_the_text_never_exceeds_its_budget_whatever_the_budget(tmp_path: Path) -> None:
    repo = await repo_with(tmp_path, {f"m{i}.py": f"X{i} = '" + "y" * 700 + "'\n" for i in range(8)})
    ask = " ".join(f"m{i}.py" for i in range(8))
    dep = briefing.DependencyOutput("t1", "Dep", "s" * 900, ["m0.py", "m1.py"])
    for budget in (600, 900, 1500, 2500, 4000, 7000, 20_000):
        text = await briefing.worker_context(repo, [dep], ask, total_limit=budget)
        assert len(text) <= budget, (budget, len(text))
    assert await briefing.worker_context(repo, [dep], ask, total_limit=599) == ""  # too small for anything useful


async def test_the_reviewers_files_are_bounded_too(tmp_path: Path) -> None:
    repo = await repo_with(tmp_path, {})
    await repo.commit_branch("task/c", [(f"f{i}.py", "z" * 800) for i in range(6)], "change")
    for budget in (500, 1500, 3000, 20_000):
        text = await briefing.review_context(repo, "task/c", [f"f{i}.py" for i in range(6)], total_limit=budget)
        assert len(text) <= max(budget, len(briefing.NOTICE) + 300)


def test_the_window_decides_how_many_characters_a_prompt_may_have() -> None:
    assert limits.prompt_chars("local", {"num_ctx": 4096}) == int(4096 * 0.6) * 3
    assert limits.prompt_chars("local", {}) == int(8192 * 0.6) * 3  # the default window, not "unlimited"
    assert limits.prompt_chars("custom", {"engine": "demo"}) is None  # the scripted demo has no window
    assert limits.estimate_tokens("x" * 300) == 100 and limits.chars_for(100) == 300


class Big(DemoConnection):
    """The demo model, with every file it writes made large, and every prompt it is sent kept."""

    def __init__(self, cid: str) -> None:
        super().__init__(cid, 5)
        self.prompts: list[str] = []

    def _reply(self, user: str, system: str) -> str:
        self.prompts.append(user)
        return super()._reply(user, system)

    def _work(self, prompt: str) -> str:
        data = json.loads(super()._work(prompt))
        for f in data.get("files", []):
            f["content"] += "".join(f"# line {i}: " + "w" * 80 + "\n" for i in range(150))
        return json.dumps(data)


async def small_window_mission(env: Env, num_ctx: int | None) -> Big:
    t = await make_team(env, coders=2)
    conn = Big(t["connection"]["id"])
    if num_ctx is not None:  # the team's connection is now a local model with that window (never contacted: stubbed)
        async with env.c.db.session() as s:
            row = await s.get(ProviderConnection, conn.id)
            assert row is not None
            row.kind, row.config = "local", {"model": "m", "base_url": "http://127.0.0.1:11434", "num_ctx": num_ctx}
            await s.commit()

    async def build(_s: Any, _row: Any) -> Big:
        return conn

    env.c.workforce.d.build_connection = build
    m = await new_mission(env, t["team"]["id"])
    d = await drive(env, m["id"], wait_s=120)
    assert d["mission"]["status"] == "completed", d["mission"]
    return conn


async def test_every_prompt_of_a_mission_fits_the_small_window_it_was_made_for(env: Env) -> None:
    conn = await small_window_mission(env, 4096)
    allowed = limits.prompt_chars("local", {"num_ctx": 4096}) or 0
    work = [p for p in conn.prompts if p.splitlines()[0] == P.WORKER]
    review = [p for p in conn.prompts if p.splitlines()[0] == P.REVIEWER]
    assert len(work) >= 3 and len(review) >= 3
    for p in work + review:
        assert len(p) + briefing.SYSTEM_RESERVE_CHARS <= allowed, len(p)
        assert limits.estimate_tokens(p) <= 4096 * 0.6  # and so, by the estimate, within 60% of the window
    # the budget did not just empty the context: the dependent task still saw a file its dependencies wrote
    t3 = next(p for p in work if "Task key: t3" in p)
    assert "=== FILE:" in t3


async def test_a_connection_without_a_window_keeps_the_full_context(env: Env) -> None:
    unbounded = await small_window_mission(env, None)
    biggest = max(len(p) for p in unbounded.prompts if p.splitlines()[0] == P.WORKER)
    assert biggest > (limits.prompt_chars("local", {"num_ctx": 4096}) or 0)  # the demo's prompts would NOT have fit


async def test_a_diff_larger_than_the_window_is_shortened_not_sent_whole(env: Env) -> None:
    conn = await small_window_mission(env, 4096)
    reviews = [p for p in conn.prompts if p.splitlines()[0] == P.REVIEWER]
    assert any("(diff shortened)" in p for p in reviews)


# ---------------------------------------------------------------- the same request again
class Seen(Provider):
    """Keeps every complete request (system and user message) exactly as the model was sent it."""

    def __init__(self, *lose: str, says: str = "absent") -> None:
        super().__init__(*lose, says=says)
        self.requests: list[tuple[str | None, list[tuple[str, str]], float]] = []

    async def stream(self, request: GenerationRequest) -> Any:
        label = self.label(next(m.content for m in reversed(request.messages) if m.role == "user"))
        if label == CORE:
            self.requests.append(
                (request.idempotency_key, [(m.role, m.content) for m in request.messages], request.timeout_s)
            )
        async for chunk in super().stream(request):
            yield chunk


async def test_an_uncertain_request_is_resent_exactly_even_if_the_repository_and_agent_changed(env: Env) -> None:
    provider = Seen(CORE)
    mission = await start(env, provider)
    await until(env, mission, lambda d: d["mission"]["status"] == "recovering")
    assert len(provider.requests) == 1
    # Everything the prompt is built from changes while the outcome is unknown ...
    repo = Repo(env.c.repos_dir / mission)
    await repo.commit_branch("task/other", [("core.py", "NEW_FILE_ON_MAIN = True\n")], "someone else merged this")
    await repo.merge("task/other", "merge other")
    assert "core.py" in await repo.files("main")
    for agent in (await env.api("GET", "/agents")).json()["agents"]:  # every agent is edited too
        spec = {**agent["spec"], "instructions": "A COMPLETELY DIFFERENT INSTRUCTION"}
        assert (await env.api("PUT", f"/agents/{agent['id']}", json={"spec": spec})).status_code == 200
    # ... and a new build of the prompt would indeed differ (this is what must NOT be sent):
    rebuilt = await briefing.worker_context(repo, [], "Write the core module")
    assert "NEW_FILE_ON_MAIN" in rebuilt
    await check(env)
    d = await drive(env, mission, until=DONE)
    assert d["mission"]["status"] == "completed", d["mission"]
    first, second = provider.requests[0], provider.requests[1]
    assert first[0] == second[0]  # the same key
    assert first[1] == second[1]  # the same system message and the same prompt, byte for byte
    assert "NEW_FILE_ON_MAIN" not in second[1][1][1] and "COMPLETELY DIFFERENT" not in second[1][0][1]


def test_a_stored_request_keeps_the_system_message_and_old_rows_still_read() -> None:
    packed = wf_context._pack("You are Coder A.", "Write it.")
    assert wf_context._unpack(packed) == ("You are Coder A.", "Write it.")
    assert wf_context._unpack("just the prompt, as an old row stored it") == (
        None,
        "just the prompt, as an old row stored it",
    )
    assert wf_context._unpack(None) == (None, None)
    assert wf_context._unpack('{"v": 7, "x": 1}') == (None, '{"v": 7, "x": 1}')  # not ours: treated as plain text


async def test_a_repeat_with_a_changed_prompt_is_refused_and_a_changed_system_message_is_not_used(env: Env) -> None:
    from app.services import external_ops as ext

    org = await owner_org_id(env)
    key = {"organization_id": org, "key": "model:m1:x", "kind": "model_call", "target": "c", "idempotency": "provider"}
    first = await ext.begin(
        env.c.db,
        **key,
        epoch="e",
        input_value="P",
        request_text=wf_context._pack("S", "P"),  # type: ignore[arg-type]
    )
    assert first.action != "conflict"
    again = await ext.begin(
        env.c.db,
        **key,
        epoch="e",
        input_value="P2",
        request_text=wf_context._pack("S", "P2"),  # type: ignore[arg-type]
    )
    assert again.action == "conflict"  # a different prompt under the same identity is not sent
    stored = await wf_context._stored_request(env.c.workforce.d, org, "model:m1:x")
    assert wf_context._unpack(stored) == ("S", "P")  # and what was kept is the first request, system message included


async def test_the_reviewer_also_sees_the_rules_and_code_the_change_has_to_agree_with(tmp_path: Path) -> None:
    repo = Repo(tmp_path / "r")
    await repo.init("hi")
    await repo.commit_branch("seed", [("NOTES.md", "Money is cents.\n"), ("pricing.py", "def p(): ...\n")], "seed")
    await repo.merge("seed", "seed")
    await repo.commit_branch("task/x", [("order.py", "import pricing\n")], "x")
    text = await briefing.review_context(
        repo, "task/x", ["order.py"], background=["NOTES.md", "pricing.py", "order.py"]
    )
    assert "Money is cents." in text and "def p(): ..." in text
    assert text.index("order.py") < text.index("NOTES.md")  # the change first
    assert text.count("=== FILE: order.py") == 1
