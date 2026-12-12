"""Review and correction: the reviewer sees the change, a rejection names a problem, the rounds are bounded, the
mission's own checks cannot be skipped, and what is delivered is what was accepted."""

from __future__ import annotations

import io
import json
import zipfile
from typing import Any

from app.workforce import prompts as P

from .conftest import Env
from .team_helpers import make_team
from .test_d_worker_session import Script, act, go
from .test_m3_verification import BAD, GOOD, UNITTEST, Checker


class Reviewed(Script):
    """A worker that writes its file in every attempt, and a reviewer that answers from a list."""

    def __init__(self, verdicts: list[dict[str, Any]], content: str = GOOD) -> None:
        super().__init__([])
        self.verdicts, self.content, self.turn = verdicts, content, 0

    def __call__(self, user: str, system: str) -> str | None:
        head = user.splitlines()[0]
        if head == P.WORKER:
            self.prompts.append(user)
            self.turn += 1
            return (
                act("write", path="calc.py", content=f"{self.content}# {self.turn}\n") if self.turn % 2 else "FINAL: ok"
            )
        if head == P.REVIEWER:
            self.reviews.append(user)
            return json.dumps(self.verdicts[min(len(self.reviews), len(self.verdicts)) - 1])
        return super().__call__(user, system)


APPROVE = {"verdict": "approve", "summary": "ok", "comments": []}
REJECT = {"verdict": "request_changes", "summary": "add() has no docstring", "comments": []}


async def test_the_reviewer_receives_the_changed_files(env: Env) -> None:
    script = Reviewed([APPROVE])
    d = await go(env, script, Checker())
    assert d["mission"]["status"] == "completed"
    assert "calc.py" in script.reviews[0] and "return a + b" in script.reviews[0]


async def test_a_change_request_must_name_a_problem(env: Env) -> None:
    script = Reviewed([{"verdict": "request_changes", "summary": " ", "comments": [""]}, APPROVE])
    d = await go(env, script, Checker())
    assert d["mission"]["status"] == "completed" and d["tasks"][0]["attempts"] == 1  # the empty one sent nothing back
    assert len(script.reviews) == 2  # asked again for a usable verdict


async def test_review_rounds_are_bounded(env: Env) -> None:
    script = Reviewed([REJECT])
    limits: Any = {"limits": {"worker_steps": 4, "max_retries": 5, "max_review_rounds": 1, "max_replans": 0}}
    d = await go(env, script, Checker(), limits=limits)
    assert d["mission"]["status"] == "failed" and len(script.reviews) == 2  # the first pass and one correction
    assert "1 rounds of correction" in d["tasks"][0]["error"]["message"]


async def test_the_delivered_files_are_the_accepted_versions(env: Env) -> None:
    script = Reviewed([REJECT, APPROVE])
    d = await go(env, script, Checker())
    assert d["mission"]["status"] == "completed"
    accepted = f"{GOOD}# 3\n"  # the version of the second attempt; the first was rejected
    r = await env.api("GET", f"/missions/{d['mission']['id']}/files.zip")
    assert zipfile.ZipFile(io.BytesIO(r.content)).read("calc.py").decode() == accepted


async def test_a_mission_can_require_a_check_the_worker_did_not_ask_for(env: Env) -> None:
    checker = Checker()
    script = Script([act("write", path="calc.py", content=BAD), "FINAL: ok"] * 4)
    limits: Any = {
        "limits": {"worker_steps": 4, "max_retries": 0, "max_replans": 0},
        "required_checks": [UNITTEST],
    }
    d = await go(env, script, checker, limits=limits)
    assert checker.calls and d["pull_requests"] == [] and d["mission"]["status"] == "failed"
    assert d["tasks"][0]["error"]["code"] == "CHECKS_FAILED"


async def test_a_required_check_that_may_not_run_is_refused_at_creation(env: Env) -> None:
    team = await make_team(env, coders=1)
    body = {"team_id": team["team"]["id"], "title": "x", "objective": "y", "required_checks": ["rm -rf /"]}
    r = await env.api("POST", "/missions", json=body)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "invalid_check", r.text
