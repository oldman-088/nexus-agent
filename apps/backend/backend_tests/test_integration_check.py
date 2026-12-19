"""After every part is merged the checks run on the whole; when the parts do not fit, the manager plans the fix."""

from __future__ import annotations

import json
from typing import Any

from app.workforce import prompts as P
from app.workforce.verify import Command, CommandResult

from .conftest import Env
from .team_helpers import drive
from .test_m3_verification import GOOD, UNITTEST, Model, answer, go


class FailsOnMain:
    """Passes every task's own check; the check of the merged whole fails ``times`` times, then passes."""

    def __init__(self, times: int) -> None:
        self.times, self.integration_runs = times, 0

    async def run(self, _ref: Any, workdir: str, _files: Any, commands: list[Command]) -> list[CommandResult]:
        failing = False
        if workdir == "verify/integration":
            self.integration_runs += 1
            failing = self.integration_runs <= self.times
        return [
            CommandResult(c.text, True, 1 if failing else 0, "FAIL: parts do not fit\n" if failing else "OK\n")
            for c in commands
        ]


class WithFix(Model):
    def __init__(self) -> None:
        super().__init__(answer(GOOD, [UNITTEST]))
        self.fix_prompts: list[str] = []
        self.workers = 0

    def __call__(self, user: str, system: str) -> str | None:
        head = user.splitlines()[0]
        if head == P.REPLAN:
            self.fix_prompts.append(user)
            task = {
                "id": f"i{len(self.fix_prompts)}",
                "title": f"Fit the parts {len(self.fix_prompts)}",
                "description": "d",
                "role": "coder",
                "depends_on": [],
            }
            return json.dumps({"replacements": [task]})
        if head == P.WORKER:
            self.workers += 1
            return json.dumps(answer(GOOD + f"# fitted {self.workers}\n", [UNITTEST]))
        return super().__call__(user, system)


async def test_parts_that_do_not_fit_send_the_manager_back_to_plan_then_complete(env: Env) -> None:
    await env.api("PUT", "/quality-settings", json={"required_checks": [UNITTEST]})
    model, chk = WithFix(), FailsOnMain(times=1)
    d = await go(env, model, chk)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert chk.integration_runs == 2 and "parts do not fit" in model.fix_prompts[0]
    assert [t["key"] for t in d["tasks"]] == ["t1", "i1"]


async def test_after_the_limit_the_mission_waits_for_the_owner_with_the_reason_then_resume_counts_again(
    env: Env,
) -> None:
    await env.api("PUT", "/quality-settings", json={"required_checks": [UNITTEST]})
    model, chk = WithFix(), FailsOnMain(times=3)
    d = await go(
        env, model, chk, until=("paused", "completed", "failed")
    )  # the default limit is 2 re-plans: 3 failed checks in all
    mission = d["mission"]
    assert mission["status"] == "paused" and mission["pause_reason"] == "integration_failed"
    assert len(model.fix_prompts) == 2 and chk.integration_runs == 3
    assert (
        "parts do not fit" in mission["integration_failure"]["report"]
        and mission["integration_failure"]["replans"] == 2
    )
    # the owner decides to go on: the count starts again, the next check passes and the mission completes
    assert (await env.api("POST", f"/missions/{mission['id']}/resume")).status_code == 200
    d = await drive(env, mission["id"])
    assert d["mission"]["status"] == "completed" and chk.integration_runs == 4
    assert d["mission"]["integration_failure"] is None and len(model.fix_prompts) == 2


async def test_the_limit_can_be_set_per_mission_within_a_ceiling(env: Env) -> None:
    from .team_helpers import make_team

    t = await make_team(env, coders=1)
    base = {"team_id": t["team"]["id"], "title": "t", "objective": "o"}
    ok = await env.api("POST", "/missions", json={**base, "limits": {"max_integration_replans": 1}})
    assert ok.status_code == 201 and ok.json()["limits"]["max_integration_replans"] == 1
    assert (
        await env.api("POST", "/missions", json={**base, "limits": {"max_integration_replans": 9}})
    ).status_code == 422
