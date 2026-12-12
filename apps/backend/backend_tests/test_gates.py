"""The mandatory gates: only work that passed its checks, finished, and was reviewed by someone else, as reviewed,
reaches main. A model's words cannot open a gate."""

from __future__ import annotations

from typing import Any

import pytest
from app.workforce.task_runner import TaskRunner
from app.workforce.verify import Command, CommandResult

from .conftest import Env
from .test_m3_verification import GOOD, UNITTEST, Checker, Model, answer, go


class Stub:
    """A verifier that answers what it is told to, and counts how often it was asked."""

    def __init__(self, **result: Any) -> None:
        self.result, self.calls = result, 0

    async def run(self, _ref: Any, _workdir: str, _files: Any, commands: list[Command]) -> list[CommandResult]:
        self.calls += 1
        return [CommandResult(c.text, **self.result) for c in commands]


async def auto_merge(env: Env) -> None:
    r = await env.api("PUT", "/approval-policies", json={"policies": {"merge_main": "auto"}})
    assert r.status_code == 200, r.text


def nothing_merged(d: dict[str, Any], model: Model) -> None:
    assert d["mission"]["status"] != "completed"
    assert d["pull_requests"] == [] and model.reviews == []  # the reviewer is not even asked


async def test_a_required_check_that_did_not_run_blocks_the_merge(env: Env) -> None:
    await auto_merge(env)  # nobody would look before the merge: the gate is all there is
    model = Model(answer(GOOD, [UNITTEST]))
    d = await go(env, model, Stub(ran=False, reason="no daemon"))
    nothing_merged(d, model)
    assert d["tasks"][0]["error"]["code"] == "CHECKS_NOT_RUN" and d["tasks"][0]["attempts"] == 1


async def test_an_incomplete_check_blocks_the_merge(env: Env) -> None:
    await auto_merge(env)
    model = Model(answer(GOOD, [UNITTEST]))
    d = await go(env, model, Stub(ran=False, incomplete=True, reason="301 files"))
    nothing_merged(d, model)
    assert d["tasks"][0]["error"]["code"] == "CHECKS_INCOMPLETE" and d["tasks"][0]["attempts"] == 1


async def test_a_refused_check_sends_the_work_back(env: Env) -> None:
    # one command runs and passes, the other may not run: that is not a pass
    model = Model(answer(GOOD, [UNITTEST, "pytest -q"]), answer(GOOD, [UNITTEST]))
    chk = Checker()
    d = await go(env, model, chk)
    assert d["mission"]["status"] == "completed" and d["tasks"][0]["attempts"] == 2
    assert [p["status"] for p in d["pull_requests"]] == ["merged"]
    assert "only these programs may be run" in model.prompts[1]


async def test_an_approving_review_cannot_override_a_blocked_check(env: Env) -> None:
    await auto_merge(env)
    model = Model(answer(GOOD + "# BUG", [UNITTEST]))  # fails every time; the reviewer would approve anything
    d = await go(env, model, Checker())
    nothing_merged(d, model)
    assert d["tasks"][0]["error"]["code"] == "CHECKS_FAILED"
    assert (await env.api("GET", f"/missions/{d['mission']['id']}/files/calc.py")).status_code == 404


async def test_an_author_can_never_review_their_own_change(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    real = TaskRunner._open_pr

    # Roles already keep a reviewer from doing the work. Should a change ever be the reviewer's own, it stops here.
    async def signed_by_the_reviewer(self: TaskRunner, task: Any, _worker: Any, *rest: Any) -> Any:
        return await real(self, task, self.c.reviewer, *rest)

    monkeypatch.setattr(TaskRunner, "_open_pr", signed_by_the_reviewer)
    model = Model(answer(GOOD))
    d = await go(env, model, Checker())
    assert d["mission"]["status"] != "completed" and model.reviews == []
    assert d["tasks"][0]["error"]["code"] == "NO_INDEPENDENT_REVIEWER"
    assert all(p["status"] != "merged" for p in d["pull_requests"])


async def test_a_branch_changed_after_review_is_not_merged(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    await auto_merge(env)
    real = TaskRunner._review
    changed: list[str] = []

    async def review_then_change(self: TaskRunner, pr: Any, task: Any, limits: Any) -> Any:
        verdict = await real(self, pr, task, limits)
        if not changed:  # once: somebody writes to the branch after the reviewer read it
            changed.append(pr.branch)
            await self.c.repo.commit_branch(pr.branch, [("calc.py", "unreviewed = True\n")], "late change")
        return verdict

    monkeypatch.setattr(TaskRunner, "_review", review_then_change)
    d = await go(env, Model(answer(GOOD)), Checker())
    assert [p["status"] for p in d["pull_requests"]] == ["closed", "merged"]
    assert (await env.api("GET", f"/missions/{d['mission']['id']}/files/calc.py")).json()["content"] == GOOD
