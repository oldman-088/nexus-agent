"""A tool action's identity is made by the server from the run and the action itself, never from the id a model attached
to the call (MOCK tools and models; nothing external runs)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from app.connections.base import ConnectionFailure
from app.core.ids import new_id
from app.runtimes.context import DEFAULT_STATE, RunCtx
from app.runtimes.tooling import run_tool_call
from app.services import external_ops as ext
from app.tools.registry import ToolDef
from app.workforce.context import call_role

from .conftest import Env, owner_org_id
from .fakes import ScriptedConnection
from .test_external_operations import counting_tool
from .test_op_resolution import resolve, setup
from .test_runtime import action, setup_agent


async def make_ctx(env: Env, run_id: str, state: dict[str, Any] | None = None) -> RunCtx:
    org = await owner_org_id(env)
    return RunCtx(
        run_id=run_id,
        organization_id=org,
        agent_id="agent_x",
        agent_name="X",
        spec={"tools": ["file_write"], "tool_config": {}, "approval_tools": []},
        conversation_id=None,
        user_id=None,
        state=dict(state if state is not None else DEFAULT_STATE),
    )


async def call(env: Env, ctx: RunCtx, path: str, call_id: str = "call_1") -> dict[str, Any]:
    return await run_tool_call(env.c.runtime.deps, ctx, "file_write", {"path": path, "content": "x"}, call_id)


async def ledger(env: Env) -> list[dict[str, Any]]:
    return (await env.api("GET", "/external-operations?limit=500")).json()["operations"]  # type: ignore[no-any-return]


async def test_a_model_supplied_call_id_cannot_stand_for_another_action(env: Env) -> None:
    calls = counting_tool(env, "file_write")
    ctx = await make_ctx(env, new_id("run"))
    first = await call(env, ctx, "a.txt", call_id="call_1")
    second = await call(env, ctx, "b.txt", call_id="call_1")  # the same id, a different action
    assert first["ok"] and second["ok"] and len(calls) == 2  # the second really ran: not answered with the first
    keys = {r["key"] for r in await ledger(env)}
    assert len(keys) == 2 and not any("call_1" in k for k in keys)


async def test_an_action_asked_again_after_it_was_observed_is_a_new_action(env: Env) -> None:
    calls = counting_tool(env, "file_write")
    ctx = await make_ctx(env, new_id("run"))
    await call(env, ctx, "a.txt")
    await call(env, ctx, "a.txt")  # the agent really wants it done twice (the result of the first was seen)
    assert len(calls) == 2
    assert len({r["key"] for r in await ledger(env)}) == 2


async def test_after_a_crash_the_same_action_is_recognised_whatever_id_the_model_gives_now(env: Env) -> None:
    calls = counting_tool(env, "file_write")
    run_id = new_id("run")
    before = dict(DEFAULT_STATE)  # the last checkpoint: the call below was not yet observed in it
    await call(env, await make_ctx(env, run_id, before), "a.txt", call_id="call_old")
    assert len(calls) == 1
    # the process died before the checkpoint; the resumed run asks again, with a brand-new call id
    again = await call(env, await make_ctx(env, run_id, before), "a.txt", call_id="call_new")
    assert again["ok"] and len(calls) == 1  # answered from the record: never executed twice


async def test_an_interrupted_action_stays_blocked_until_the_owner_decides(env: Env) -> None:
    calls: list[int] = []

    async def handler(args: dict[str, Any], _c: Any) -> dict[str, Any]:
        calls.append(1)
        if len(calls) == 1:
            raise asyncio.CancelledError  # the process was stopped while the tool worked
        return {"done": True}

    gateway = env.c.runtime.deps.gateway
    old = gateway._tools["file_write"]
    gateway._tools["file_write"] = ToolDef(
        "file_write", old.description, old.input_schema, handler, requires_approval=False, risk=old.risk, timeout_s=5
    )
    run_id = new_id("run")
    before = dict(DEFAULT_STATE)
    with pytest.raises(asyncio.CancelledError):
        await call(env, await make_ctx(env, run_id, before), "a.txt")
    [row] = await ledger(env)
    assert row["status"] == "unknown"
    blocked = await call(env, await make_ctx(env, run_id, before), "a.txt", call_id="whatever")
    assert not blocked["ok"] and blocked["error"]["code"] == "outcome_unknown" and len(calls) == 1
    done = await resolve(env, row["id"], outcome="failed", note="looked at the disk: the file is not there")
    assert done.status_code == 200
    ok = await call(env, await make_ctx(env, run_id, before), "a.txt")
    assert ok["ok"] and len(calls) == 2  # checked and confirmed not done: now it runs


async def test_the_ledger_refuses_a_key_reused_for_different_input(env: Env) -> None:
    org = await owner_org_id(env)
    kw: dict[str, Any] = {
        "organization_id": org,
        "key": "k1",
        "kind": "tool_call",
        "target": "t",
        "idempotency": "none",
    }
    first = await ext.begin(env.c.db, input_value={"path": "a"}, **kw)
    assert first.action == "run"
    await ext.finish(env.c.db, organization_id=org, key="k1", status="succeeded", output={"ok": 1})
    same = await ext.begin(env.c.db, input_value={"path": "a"}, **kw)
    assert same.action == "replay"
    other = await ext.begin(env.c.db, input_value={"path": "b"}, **kw)
    assert other.action == "conflict"
    audit = (await env.api("GET", "/audit?limit=100")).json()["entries"]
    assert any(a["action"] == "external_op.key_conflict" for a in audit)


async def test_a_model_request_under_a_used_identity_with_other_content_is_not_sent(env: Env) -> None:
    conn, ctx, mid = await setup(env)
    member = ctx.manager
    assert member is not None
    assert await call_role(env.c.workforce.d, ctx, member, "first text", purpose="id:1") == "fresh answer"
    assert len(conn.sends) == 1
    with pytest.raises(ConnectionFailure) as exc:
        await call_role(env.c.workforce.d, ctx, member, "completely different text", purpose="id:1")
    assert exc.value.code == "operation_conflict" and len(conn.sends) == 1
    await env.api("POST", f"/missions/{mid}/cancel")


async def test_a_chat_run_gets_server_side_identities_and_a_repeat_runs_twice(env: Env) -> None:
    calls = counting_tool(env, "file_write")
    one = action("file_write", path="a.txt", content="x")
    fake = ScriptedConnection([one, one, "FINAL: ok"])
    agent = await setup_agent(env, fake, tools=["file_write"])
    _, run_id = await env.chat(agent["id"], "go")
    await env.wait_run(run_id)
    rows = [r for r in await ledger(env) if r["run_id"] == run_id]
    assert len(calls) == len(rows) and all(r["key"].startswith(f"tool:{run_id}:") for r in rows)
    assert len({r["key"] for r in rows}) == len(rows)
