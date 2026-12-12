"""The switch that lets chat runs ask ``runtimes/policy`` when to stop. Off by default; on or off, a run behaves
the same."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from app.core.config import Settings

from .conftest import Env
from .fakes import ScriptedConnection
from .test_runtime import action, run_chat, setup_agent

SUM = action("calculator", expression="6*7")
SCENARIOS: dict[str, tuple[list[str], dict[str, int]]] = {
    "answers": ([SUM, "FINAL: 42"], {}),
    "steps": ([action("calculator", expression=f"{i}+1") for i in range(5)], {"max_steps": 2}),
    "tool_calls": ([action("calculator", expression=f"{i}+1") for i in range(5)], {"max_tool_calls": 1}),
    "loop": ([SUM] * 4, {}),
    "protocol": (["ACTION: nonsense"] * 4, {}),
}


def test_the_shared_execution_flag_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NEXUS_SHARED_LOOP_POLICY", raising=False)
    assert Settings().shared_loop_policy is False and Settings.from_env().shared_loop_policy is False
    monkeypatch.setenv("NEXUS_SHARED_LOOP_POLICY", "1")
    assert Settings.from_env().shared_loop_policy is True


async def _outcome(env: Env, flag: bool, script: list[str], limits: dict[str, int]) -> Any:
    env.c.runtime.deps.shared_loop_policy = flag
    fake = ScriptedConnection(list(script))
    agent = await setup_agent(
        env, fake, tools=["calculator"], limits={"max_steps": 10, "timeout_s": 60, "max_tool_calls": 10, **limits}
    )
    _, run_id = await run_chat(env, agent)
    run = await env.wait_run(run_id)
    types = [e["event_type"] for e in await env.events(run_id)]
    return run["status"], (run["error"] or {}).get("code"), run["output"], types, len(fake.requests)


@pytest.mark.parametrize("name", SCENARIOS)
async def test_chat_runs_behave_the_same_with_the_flag_off_and_on(env: Env, name: str) -> None:
    script, limits = SCENARIOS[name]
    off = await _outcome(env, False, script, limits)
    assert await _outcome(env, True, script, limits) == off
    assert off[0] == ("completed" if name == "answers" else "failed"), off


async def test_turning_the_flag_off_resumes_a_saved_session(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """A chat run that stopped to wait with the flag on finishes with it off: the saved state is the same."""
    real = httpx.AsyncClient
    page = httpx.MockTransport(lambda _r: httpx.Response(200, text="hello", headers={"content-type": "text/plain"}))
    monkeypatch.setattr("app.tools.registry.httpx.AsyncClient", lambda **kw: real(transport=page, **kw))
    env.c.runtime.deps.shared_loop_policy = True
    fake = ScriptedConnection([action("http_get", url="http://127.0.0.1:4500/page"), "FINAL: it says hello"])
    agent = await setup_agent(
        env, fake, tools=["http_get"], tool_config={"http_get": {"allowed_hosts": ["127.0.0.1:4500"]}}
    )
    _, run_id = await run_chat(env, agent)
    await env.wait_run(run_id, "waiting_approval")
    env.c.runtime.deps.shared_loop_policy = False
    approval = (await env.api("GET", "/approvals")).json()["approvals"][0]
    assert (await env.api("POST", f"/approvals/{approval['id']}/approve", json={})).status_code == 200
    run = await env.wait_run(run_id)
    assert run["status"] == "completed" and run["output"] == "it says hello"
