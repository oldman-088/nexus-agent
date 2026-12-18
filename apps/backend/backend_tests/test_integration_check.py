"""After every part is merged the checks run on the whole; when the parts do not fit, the manager plans the fix."""

from __future__ import annotations

import json
from typing import Any

from app.workforce import prompts as P
from app.workforce.verify import Command, CommandResult

from .conftest import Env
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
        super().__init__(answer(GOOD, [UNITTEST]), answer(GOOD + "# fitted\n", [UNITTEST]))
        self.fix_prompts: list[str] = []

    def __call__(self, user: str, system: str) -> str | None:
        if user.splitlines()[0] == P.REPLAN:
            self.fix_prompts.append(user)
            task = {"id": "i1", "title": "Fit the parts", "description": "d", "role": "coder", "depends_on": []}
            return json.dumps({"replacements": [task]})
        return super().__call__(user, system)


async def test_parts_that_do_not_fit_send_the_manager_back_to_plan_then_complete(env: Env) -> None:
    await env.api("PUT", "/quality-settings", json={"required_checks": [UNITTEST]})
    model, chk = WithFix(), FailsOnMain(times=1)
    d = await go(env, model, chk)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert chk.integration_runs == 2 and "parts do not fit" in model.fix_prompts[0]
    assert [t["key"] for t in d["tasks"]] == ["t1", "i1"]


async def test_parts_that_never_fit_fail_the_mission_clearly(env: Env) -> None:
    await env.api("PUT", "/quality-settings", json={"required_checks": [UNITTEST]})
    d = await go(env, WithFix(), FailsOnMain(times=99))
    assert d["mission"]["status"] == "failed" and "INTEGRATION_FAILED" in json.dumps(d["mission"]["error"])
