"""The owner's project-wide settings: required checks for every mission however it starts, checking the merge result,
and listed test values that look like credentials."""

from __future__ import annotations

import asyncio
from typing import Any

from app.core.redact import REDACTED, adds_secret, fingerprint, hide_secrets
from app.db.models import Mission
from app.software_team.gitrepo import Repo
from app.workforce.task_runner import TaskRunner
from app.workforce.verify import CommandResult

from .conftest import Env, add_user, owner_org_id
from .team_helpers import drive, make_team, new_mission
from .test_approval_policies import pending
from .test_auto_delegation import classifier, send, switch
from .test_gates import auto_merge
from .test_m3_verification import GOOD, UNITTEST, Checker, Model, answer, go
from .test_mission_chat import conversation, wait_for
from .test_parallel_execution import use_conn

FAKE = "sk-test0000" + "1111222233334444"  # built here so that no file of this repository holds it


async def settings(env: Env, **body: Any) -> Any:
    r = await env.api("PUT", "/quality-settings", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def ran(checker: Checker) -> list[str]:
    return [
        command for call in checker.calls if call[0] != "verify/integration" for command in call[2]
    ]  # the whole-project check after the merge is not a task's check


async def test_project_checks_apply_to_a_mission_that_asked_for_none(env: Env) -> None:
    await settings(env, required_checks=[UNITTEST])
    chk = Checker()
    d = await go(env, Model(answer(GOOD)), chk)  # the worker asks for no check
    assert d["mission"]["status"] == "completed" and ran(chk) == [UNITTEST]


async def test_a_mission_adds_checks_and_cannot_remove_a_project_one(env: Env) -> None:
    await settings(env, required_checks=[UNITTEST])
    extra = "python -m compileall -q ."
    chk = Checker()
    real = env.api

    async def with_checks(method: str, path: str, **kw: Any) -> Any:
        if method == "POST" and path == "/missions":
            kw["json"] = {**kw["json"], "required_checks": [extra]}
        return await real(method, path, **kw)

    env.api = with_checks  # type: ignore[method-assign]
    d = await go(env, Model(answer(GOOD)), chk)
    env.api = real  # type: ignore[method-assign]
    assert d["mission"]["status"] == "completed" and ran(chk) == [UNITTEST, extra]


async def test_required_checks_are_never_cut_by_the_command_limit(env: Env) -> None:
    project = [f"python -c {n}" for n in (1, 2, 3)]
    await settings(env, required_checks=project)
    chk = Checker()
    real = env.api

    async def with_checks(method: str, path: str, **kw: Any) -> Any:
        if method == "POST" and path == "/missions":
            kw["json"] = {**kw["json"], "required_checks": ["python -c 4", "python -c 5"]}
        return await real(method, path, **kw)

    env.api = with_checks  # type: ignore[method-assign]
    d = await go(env, Model(answer(GOOD, ["python -c 9"])), chk)
    env.api = real  # type: ignore[method-assign]
    assert d["mission"]["status"] == "completed"
    assert ran(chk) == [*project, "python -c 4", "python -c 5", "python -c 9"]  # nothing asked for is left out


async def test_too_many_of_the_workers_own_checks_stop_the_change_and_are_not_dropped(env: Env) -> None:
    await settings(env, required_checks=[UNITTEST])
    many = [f"python -c {n}" for n in range(5)]
    d = await go(env, Model(answer(GOOD, many)), Checker())
    assert d["mission"]["status"] != "completed" and d["pull_requests"] == []
    assert d["tasks"][0]["error"]["code"] == "CHECK_REFUSED"


async def test_the_missions_checks_are_stored_and_survive_a_reload(env: Env) -> None:
    team = await make_team(env, coders=1)
    m = await new_mission(env, team["team"]["id"], required_checks=["  python -c 1  "])
    async with env.c.db.session() as s:
        row = await s.get(Mission, m["id"])
        assert row is not None and row.state["required_checks"] == ["python -c 1"]
    await env.api("POST", f"/missions/{m['id']}/cancel")


async def test_a_mission_started_from_the_manager_chat_has_the_project_checks(env: Env) -> None:
    """The real chat route: a message in the manager's conversation becomes a mission nobody gave a check."""
    await settings(env, required_checks=[UNITTEST])
    team = await make_team(env, coders=1)
    use_conn(env, classifier("work"), delay_ms=0)
    chk = Checker()
    env.c.workforce.d.verifier = chk
    conv = await conversation(env, team["manager"]["id"])
    await switch(env, conv, True)
    mid = (await send(env, conv, "Build a greeting module"))["delegation"]["mission"]["id"]
    await wait_for(env, mid, "awaiting_plan_approval")
    d = await drive(env, mid)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert chk.calls and all(call[2] == [UNITTEST] for call in chk.calls)


async def test_only_an_owner_or_admin_changes_the_settings_and_it_is_audited(env: Env) -> None:
    assert (await env.api("GET", "/quality-settings")).json() == {
        "required_checks": [],
        "check_merge_result": False,
        "fake_secrets": [],
    }
    for bad in ({"required_checks": ["rm -rf /"]}, {"fake_secrets": [FAKE]}, {"other": 1}):
        assert (await env.api("PUT", "/quality-settings", json=bad)).status_code == 422, bad
    await settings(env, check_merge_result=True)
    entries = (await env.api("GET", "/audit")).json()["entries"]
    assert "quality_settings.update" in [e["action"] for e in entries]
    headers = await add_user(env, email="viewer@example.com", role="viewer", org_id=await owner_org_id(env))
    r = await env.client.put("/api/v1/quality-settings", json={}, headers=headers)
    assert r.status_code == 403


async def test_the_merge_result_is_checked_when_main_moved(env: Env, monkeypatch: Any) -> None:
    """The branch passes on its own; main moves; with the option the check runs again on what the merge would give."""
    await auto_merge(env)
    await settings(env, required_checks=[UNITTEST], check_merge_result=True)
    moved: list[str] = []

    async def behind(self: Repo, branch: str, base: str = "main") -> bool:
        moved.append(branch)
        return True

    monkeypatch.setattr(Repo, "behind", behind)
    chk = Checker()
    d = await go(env, Model(answer(GOOD)), chk)
    assert d["mission"]["status"] == "completed" and moved
    assert ran(chk) == [UNITTEST, UNITTEST]  # once on the branch, once on the merge result


class PassesOnTheBranchOnly(Checker):
    """The first run (the branch) passes; every later one (the merge result) fails."""

    async def run(self, ref: Any, workdir: str, files: Any, commands: Any) -> Any:
        results = await super().run(ref, workdir, files, commands)
        if workdir.endswith("0"):  # the attempt number of the check made just before the merge
            return [CommandResult(r.command, True, 1, "broken together with main") for r in results]
        return results


async def test_a_merge_result_that_fails_is_not_merged(env: Env, monkeypatch: Any) -> None:
    await auto_merge(env)
    await settings(env, required_checks=[UNITTEST], check_merge_result=True)

    async def behind(self: Repo, branch: str, base: str = "main") -> bool:
        return True

    monkeypatch.setattr(Repo, "behind", behind)
    d = await go(env, Model(answer(GOOD)), PassesOnTheBranchOnly())
    assert d["mission"]["status"] != "completed"
    assert {p["status"] for p in d["pull_requests"]} == {"closed"}
    assert d["tasks"][0]["error"]["code"] == "CHECKS_FAILED"


async def test_merged_tree_is_the_result_of_the_merge_and_changes_nothing(tmp_path: Any) -> None:
    repo = Repo(tmp_path / "r")
    await repo.init("readme")
    await repo.commit_branch("task/a", [("a.txt", "a")], "a")
    assert not await repo.behind("task/a")
    await repo.commit_branch("task/b", [("b.txt", "b")], "b")
    await repo.merge("task/b", "merge b")
    head = await repo.head("main")
    tree = await repo.merged_tree("task/a")
    assert tree and {p for p, _ in await repo.tree(tree)} >= {"a.txt", "b.txt"}
    assert await repo.behind("task/a") and await repo.head("main") == head


def test_only_a_listed_value_is_let_through() -> None:
    listed = [fingerprint(FAKE)]
    other = "sk-real9999" + "8888777766665555"
    assert adds_secret("", f"key = '{FAKE}'") and not adds_secret("", f"key = '{FAKE}'", listed)
    assert adds_secret("", f"{FAKE} {other}", listed)
    shown = hide_secrets(f"{FAKE} {other}", listed)
    assert FAKE in shown and other not in shown and REDACTED in shown


async def test_an_unlisted_value_that_looks_like_a_key_is_not_merged(env: Env) -> None:
    d = await go(env, Model(answer(GOOD + f"EXAMPLE = '{FAKE}'\n")), Checker())
    error = d["tasks"][0]["error"]
    assert error["code"] == "SECRET_IN_CHANGE" and fingerprint(FAKE) in error["message"] and FAKE not in str(d)


async def test_listed_test_data_can_be_merged(env: Env) -> None:
    await settings(env, fake_secrets=[fingerprint(FAKE)])
    d = await go(env, Model(answer(GOOD + f"EXAMPLE = '{FAKE}'\n")), Checker())
    assert d["mission"]["status"] == "completed", d["mission"]["error"]


async def test_a_check_made_required_while_the_merge_waits_is_run_before_merging(env: Env) -> None:
    team = await make_team(env, coders=1, delay=5)
    chk = Checker()
    env.c.workforce.d.verifier = chk
    m = await new_mission(env, team["team"]["id"], auto_approve_plan=True)
    async with asyncio.timeout(60):
        while not (waiting := await pending(env, "merge_pr")):  # noqa: ASYNC110
            await asyncio.sleep(0.05)
    assert chk.calls == []  # nothing was required when the change was reviewed
    await settings(env, required_checks=[UNITTEST])
    r = await env.api("POST", f"/approvals/{waiting[0]['id']}/approve", json={})
    assert r.status_code == 200, r.text
    async with asyncio.timeout(60):
        while not chk.calls:  # noqa: ASYNC110
            await asyncio.sleep(0.05)
    assert ran(chk)[0] == UNITTEST
    await env.api("POST", f"/missions/{m['id']}/cancel")


async def test_after_a_restart_the_checks_that_had_passed_are_run_again_before_the_merge(
    env: Env, monkeypatch: Any
) -> None:
    await auto_merge(env)
    real = TaskRunner._check_before_merge

    async def restarted(self: TaskRunner, *args: Any) -> None:
        self.c.checked.clear()  # what a new process would not know
        await real(self, *args)

    monkeypatch.setattr(TaskRunner, "_check_before_merge", restarted)
    chk = Checker()
    d = await go(env, Model(answer(GOOD, [UNITTEST])), chk)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert ran(chk) == [UNITTEST, UNITTEST]  # once for the review, and again before merging


async def test_waiting_for_the_merge_lock_is_not_taken_for_a_stalled_worker(env: Env, monkeypatch: Any) -> None:
    """One merge's checks take longer than the stall limit while another task waits for the lock."""
    await auto_merge(env)
    await settings(env, required_checks=[UNITTEST], check_merge_result=True)

    async def behind(self: Repo, branch: str, base: str = "main") -> bool:
        return True

    monkeypatch.setattr(Repo, "behind", behind)

    class Slow(Checker):
        async def run(self, ref: Any, workdir: str, files: Any, commands: Any) -> Any:
            if workdir.endswith("0"):  # the check made under the merge lock
                await asyncio.sleep(9)
            return await super().run(ref, workdir, files, commands)

    team = await make_team(env, coders=2, delay=5)
    env.c.workforce.d.verifier = Slow()
    m = await new_mission(env, team["team"]["id"], auto_approve_plan=True, limits={"stall_s": 3})
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    # a task taken away as stalled would be given out again and count another attempt
    assert [t["attempts"] for t in d["tasks"]] == [1, 1, 1], d["tasks"]
