"""A replan gives the work a new task; what the old task already did outside is not done again."""

from __future__ import annotations

from typing import Any

from app.workforce import prompts as P

from .conftest import Env
from .test_d_worker_session import Script, act, go
from .test_m3_verification import GOOD, Checker

NOTE = "the release was announced"


async def test_a_replan_does_not_repeat_a_completed_external_operation(env: Env) -> None:
    save = act("memory_save", scope="agent", content=NOTE)
    # the first task does the action and then fails for good (no file written); its replacement asks for it again
    script = Script([save, "FINAL: nothing", save, act("write", path="calc.py", content=GOOD), "FINAL: ok"])
    real = env.api

    async def with_tool(method: str, path: str, **kw: Any) -> Any:
        if method == "POST" and path == "/agents":
            kw["json"] = {**kw["json"], "tools": ["memory_save"]}
        return await real(method, path, **kw)

    env.api = with_tool  # type: ignore[method-assign]
    limits = {"limits": {"worker_steps": 8, "max_retries": 0, "max_replans": 1}}
    d = await go(env, script, Checker(), limits=limits)
    env.api = real  # type: ignore[method-assign]

    assert [t["status"] for t in d["tasks"]].count("replaced") == 1, d["tasks"]
    assert sum(1 for p in script.prompts if p.splitlines()[0] == P.WORKER) == 5 and not script.steps
    saved = (await env.api("GET", "/memories")).json()["memories"]
    assert [m["content"] for m in saved] == [NOTE]
    actions = [e["action"] for e in (await env.api("GET", "/audit")).json()["entries"]]
    assert "tool.not_repeated" in actions
