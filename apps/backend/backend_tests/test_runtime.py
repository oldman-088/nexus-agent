from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from app.connections.base import ConnectionFailure, ToolCall
from app.runtimes.base import UnsupportedOperation
from app.runtimes.textproto import parse

from .conftest import Env
from .fakes import ScriptedConnection


async def setup_agent(env: Env, fake: ScriptedConnection, **spec: Any) -> dict[str, Any]:
    env.use(fake)
    conn = (
        await env.api("POST", "/connections", json={"kind": "local", "name": "fake", "config": {"model": "m"}})
    ).json()
    return await env.make_agent(connection_id=conn["id"], **spec)


def action(tool: str, **inp: Any) -> str:
    return "ACTION: " + json.dumps({"tool": tool, "input": inp})


async def run_chat(env: Env, agent: dict[str, Any], text: str = "go") -> tuple[str, str]:
    return await env.chat(agent["id"], text)


def types(events: list[dict[str, Any]]) -> list[str]:
    return [e["event_type"] for e in events]


async def test_text_protocol_tool_call_then_final_answer(env: Env) -> None:
    fake = ScriptedConnection([action("calculator", expression="6*7"), "FINAL: The answer is 42."])
    agent = await setup_agent(env, fake, tools=["calculator"])
    conv_id, run_id = await run_chat(env, agent, "what is 6*7?")
    run = await env.wait_run(run_id)
    assert run["status"] == "completed" and run["output"] == "The answer is 42."

    events = await env.events(run_id)
    got = types(events)
    expected = [
        "run.created",
        "run.started",
        "agent.started",
        "tool.execution.started",
        "tool.execution.completed",
        "checkpoint.created",
        "agent.message",
        "agent.completed",
        "run.completed",
    ]
    it = iter(got)
    assert all(t in it for t in expected), got  # all of them, in this order (other events may sit between)
    done = next(e for e in events if e["event_type"] == "tool.execution.completed")
    assert done["payload"]["output"]["result"] == 42
    assert [e["sequence"] for e in events] == list(range(1, len(events) + 1))  # monotonic per run, no gaps

    # The second model call saw the observation, and the system prompt carried the text protocol.
    second = fake.requests[1].messages
    assert any(m.role == "tool" and m.content.startswith("OBSERVATION:") and "42" in m.content for m in second)
    assert "[NEXUS-ACTION-PROTOCOL v1]" in fake.requests[0].messages[0].content and not fake.requests[0].tools

    conv = (await env.api("GET", f"/conversations/{conv_id}")).json()
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"] and conv["messages"][1][
        "content"
    ] == "The answer is 42."


async def test_final_answer_streams_without_persisting_every_chunk(env: Env) -> None:
    fake = ScriptedConnection(["FINAL: " + "streamed answer " * 5], chunk=5)
    agent = await setup_agent(env, fake, tools=["calculator"])
    from app.db.models import Organization
    from sqlalchemy import select

    async with env.c.db.session() as s:
        org = (await s.execute(select(Organization.id))).scalar_one()
    seen: list[dict[str, Any]] = []
    async with env.c.bus.subscribe(org) as queue:
        _, run_id = await run_chat(env, agent)
        await env.wait_run(run_id)
        while not queue.empty():
            ev = queue.get_nowait()
            if ev:
                seen.append(ev)
    stream = [e for e in seen if e["event_type"] == "agent.stream"]
    assert len(stream) > 3 and all(e["seq"] is None for e in stream)  # live only, no replay id
    offsets = [e["payload"]["offset"] for e in stream]
    assert offsets[0] == 0 and offsets == sorted(offsets)
    assert "".join(e["payload"]["text"] for e in stream).strip() == ("streamed answer " * 5).strip()
    assert "agent.stream" not in types(await env.events(run_id))  # not stored one by one
    final = next(e for e in seen if e["event_type"] == "agent.message")
    assert (
        final["payload"]["content"] == ("streamed answer " * 5).strip()
        and final["payload"]["message_id"] == stream[0]["payload"]["message_id"]
    )


async def test_tool_that_needs_approval_waits_then_runs(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    real = httpx.AsyncClient
    monkeypatch.setattr(
        "app.tools.registry.httpx.AsyncClient",
        lambda **kw: real(
            transport=httpx.MockTransport(
                lambda r: httpx.Response(
                    200, text="hello from the allowed host", headers={"content-type": "text/plain"}
                )
            ),
            **kw,
        ),
    )
    fake = ScriptedConnection([action("http_get", url="http://127.0.0.1:4500/page"), "FINAL: The page says hello."])
    agent = await setup_agent(
        env, fake, tools=["http_get"], tool_config={"http_get": {"allowed_hosts": ["127.0.0.1:4500"]}}
    )
    _, run_id = await run_chat(env, agent, "fetch it")

    run = await env.wait_run(run_id, "waiting_approval")
    assert run["pending"]["kind"] == "approval"
    pending = (await env.api("GET", "/approvals")).json()["approvals"]
    assert (
        len(pending) == 1
        and pending[0]["tool"] == "http_get"
        and pending[0]["input"] == {"url": "http://127.0.0.1:4500/page"}
    )
    assert (await env.api("GET", "/dashboard")).json()["pending_approvals"] == 1
    await asyncio.sleep(0.3)
    assert (await env.api("GET", f"/runs/{run_id}")).json()["run"]["status"] == "waiting_approval"  # it really waits

    ok = await env.api("POST", f"/approvals/{pending[0]['id']}/approve", json={"reason": "fine"})
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    again = await env.api("POST", f"/approvals/{pending[0]['id']}/approve", json={})
    assert again.status_code == 409  # cannot decide twice

    run = await env.wait_run(run_id)
    assert run["status"] == "completed" and run["output"] == "The page says hello."
    order = [t for t in types(await env.events(run_id)) if t.startswith(("approval", "tool"))]
    assert order == ["approval.requested", "approval.approved", "tool.execution.started", "tool.execution.completed"]
    audit = [e["action"] for e in (await env.api("GET", "/audit")).json()["entries"]]
    assert {"approval.requested", "approval.approved", "tool.execute"} <= set(audit)


async def test_rejected_approval_is_reported_to_the_model(env: Env) -> None:
    fake = ScriptedConnection(
        [action("http_get", url="http://127.0.0.1:4500/x"), "FINAL: I was not allowed to fetch it."]
    )
    agent = await setup_agent(
        env, fake, tools=["http_get"], tool_config={"http_get": {"allowed_hosts": ["127.0.0.1:4500"]}}
    )
    _, run_id = await run_chat(env, agent)
    await env.wait_run(run_id, "waiting_approval")
    approval = (await env.api("GET", "/approvals")).json()["approvals"][0]
    assert (
        await env.api("POST", f"/approvals/{approval['id']}/reject", json={"reason": "no network today"})
    ).status_code == 200
    run = await env.wait_run(run_id)
    assert run["status"] == "completed"
    obs = next(m for m in fake.requests[1].messages if m.role == "tool")
    assert '"rejected"' in obs.content and "no network today" in obs.content
    evs = await env.events(run_id)
    assert "tool.execution.started" not in types(evs)  # the tool never ran
    assert next(e for e in evs if e["event_type"] == "tool.execution.failed")["payload"]["code"] == "rejected"


async def test_viewer_cannot_decide_approvals(env: Env) -> None:
    from .conftest import add_user, owner_org_id

    fake = ScriptedConnection([action("http_get", url="http://127.0.0.1:4500/x"), "FINAL: x"])
    agent = await setup_agent(
        env, fake, tools=["http_get"], tool_config={"http_get": {"allowed_hosts": ["127.0.0.1:4500"]}}
    )
    _, run_id = await run_chat(env, agent)
    await env.wait_run(run_id, "waiting_approval")
    approval = (await env.api("GET", "/approvals")).json()["approvals"][0]
    viewer = await add_user(env, email="v@example.com", role="viewer", org_id=await owner_org_id(env))
    assert (await env.api("POST", f"/approvals/{approval['id']}/approve", headers=viewer, json={})).status_code == 403
    assert (await env.api("GET", "/approvals", headers=viewer)).status_code == 200  # may look, not decide
    await env.api("POST", f"/approvals/{approval['id']}/reject", json={})
    await env.wait_run(run_id)


async def test_native_tool_calling_is_used_when_the_connection_supports_it(env: Env) -> None:
    fake = ScriptedConnection(
        [[ToolCall(id="call_1", name="calculator", arguments={"expression": "2+2"})], "Four."], native_tools=True
    )
    agent = await setup_agent(env, fake, tools=["calculator"])
    _, run_id = await run_chat(env, agent, "2+2?")
    run = await env.wait_run(run_id)
    assert run["status"] == "completed" and run["output"] == "Four."
    assert [t.name for t in fake.requests[0].tools] == ["calculator"]
    assert "[NEXUS-ACTION-PROTOCOL" not in fake.requests[0].messages[0].content  # no text protocol with native tools
    second = fake.requests[1].messages
    assert any(m.role == "assistant" and m.tool_calls and m.tool_calls[0].id == "call_1" for m in second)
    assert any(m.role == "tool" and m.tool_call_id == "call_1" and '"result": 4' in m.content for m in second)


async def test_a_tool_the_agent_may_not_use_is_denied_and_audited(env: Env) -> None:
    fake = ScriptedConnection([action("current_time"), "FINAL: I cannot check the time."])
    agent = await setup_agent(env, fake, tools=["calculator"])
    _, run_id = await run_chat(env, agent)
    run = await env.wait_run(run_id)
    assert run["status"] == "completed"
    failed = next(e for e in await env.events(run_id) if e["event_type"] == "tool.execution.failed")
    assert failed["payload"]["code"] == "not_allowed"
    assert "tool.denied" in [e["action"] for e in (await env.api("GET", "/audit")).json()["entries"]]


async def test_invalid_tool_input_is_reported_not_executed(env: Env) -> None:
    fake = ScriptedConnection([action("calculator", wrong="x"), "FINAL: sorry"])
    agent = await setup_agent(env, fake, tools=["calculator"])
    _, run_id = await run_chat(env, agent)
    await env.wait_run(run_id)
    failed = next(e for e in await env.events(run_id) if e["event_type"] == "tool.execution.failed")
    assert failed["payload"]["code"] == "invalid_input"


async def test_loop_detection_stops_repeated_identical_actions(env: Env) -> None:
    same = action("calculator", expression="1+1")
    fake = ScriptedConnection([same, same, same, same])
    agent = await setup_agent(
        env, fake, tools=["calculator"], limits={"max_steps": 10, "timeout_s": 60, "max_tool_calls": 10}
    )
    _, run_id = await run_chat(env, agent)
    run = await env.wait_run(run_id)
    assert run["status"] == "failed" and run["error"]["code"] == "LOOP_DETECTED"
    # The second identical call got a warning in its observation before the run was stopped.
    assert any(
        "already made this exact call" in m.content for r in fake.requests for m in r.messages if m.role == "tool"
    )


async def test_tool_call_limit_and_step_limit(env: Env) -> None:
    fake = ScriptedConnection(
        [action("calculator", expression="1+1"), action("calculator", expression="2+2"), "FINAL: never"]
    )
    agent = await setup_agent(
        env, fake, tools=["calculator"], limits={"max_steps": 10, "timeout_s": 60, "max_tool_calls": 1}
    )
    _, run_id = await run_chat(env, agent)
    run = await env.wait_run(run_id)
    assert run["status"] == "failed" and run["error"]["code"] == "TOOL_LIMIT"

    fake2 = ScriptedConnection([action("calculator", expression=f"{i}+1") for i in range(5)])
    agent2 = await setup_agent(
        env, fake2, tools=["calculator"], limits={"max_steps": 2, "timeout_s": 60, "max_tool_calls": 10}
    )
    _, run2 = await run_chat(env, agent2)
    assert (await env.wait_run(run2))["error"]["code"] == "STEP_LIMIT"
    assert len(fake2.requests) == 2  # it did not call the model a third time


async def test_protocol_repair_is_bounded(env: Env) -> None:
    fake = ScriptedConnection(["just chatting, no prefix", "FINAL: ok now"])
    agent = await setup_agent(env, fake, tools=["calculator"])
    _, run_id = await run_chat(env, agent)
    run = await env.wait_run(run_id)
    assert run["status"] == "completed" and run["output"] == "ok now"
    assert "did not follow the protocol" in fake.requests[1].messages[-1].content

    bad = ScriptedConnection(["nope", "still nope", "never FINAL"])
    agent2 = await setup_agent(env, bad, tools=["calculator"])
    _, run2 = await run_chat(env, agent2)
    r2 = await env.wait_run(run2)
    assert (
        r2["status"] == "failed" and r2["error"]["code"] == "PROTOCOL_ERROR" and len(bad.requests) == 3
    )  # 1 try + 2 repairs


async def test_each_repair_is_a_new_request_with_its_own_key(env: Env) -> None:
    # The bridge refuses a key it has seen with other words, so a repair sent under the first call's key failed the run.
    fake = ScriptedConnection(["nope", "still nope", "FINAL: ok now"])
    agent = await setup_agent(env, fake, tools=["calculator"])
    _, run_id = await run_chat(env, agent)
    assert (await env.wait_run(run_id))["status"] == "completed"
    keys = [r.idempotency_key for r in fake.requests]
    assert len(keys) == 3 and len(set(keys)) == 3, keys


def test_only_leftover_closing_tags_are_forgiven_after_an_action() -> None:
    action = 'ACTION: {"tool": "calculator", "input": {"expression": "1+1"}}'
    for tail in ("</arg_value:6124c78e>", "\n</parameter>\n</invoke>\n"):
        assert parse(action + tail).kind == "action", tail
    for tail in (" and then I will delete it", "<b>x</b>", '{"tool": "other"}', "</a> more"):
        assert parse(action + tail).kind == "invalid", tail


async def test_plain_chat_without_tools_uses_no_protocol(env: Env) -> None:
    fake = ScriptedConnection(["Hello there, no prefix needed."])
    agent = await setup_agent(env, fake, tools=[])
    _, run_id = await run_chat(env, agent)
    run = await env.wait_run(run_id)
    assert run["output"] == "Hello there, no prefix needed."
    assert "ACTION" not in fake.requests[0].messages[0].content


async def test_conversation_history_is_sent_and_one_run_at_a_time(env: Env) -> None:
    fake = ScriptedConnection(["First answer.", "Second answer."])
    agent = await setup_agent(env, fake)
    conv_id, run1 = await run_chat(env, agent, "first question")
    await env.wait_run(run1)
    r = await env.api("POST", f"/conversations/{conv_id}/messages", json={"text": "second question"})
    assert r.status_code == 202
    await env.wait_run(r.json()["run"]["id"])
    contents = [m.content for m in fake.requests[1].messages if m.role != "system"]
    assert contents == ["first question", "First answer.", "second question"]


async def test_cancellation_stops_the_run_and_the_connection(env: Env) -> None:
    hold = asyncio.Event()
    fake = ScriptedConnection(["FINAL: long"], hold=hold)
    agent = await setup_agent(env, fake)
    conv_id, run_id = await run_chat(env, agent)
    await env.wait_run(run_id, "running")
    await asyncio.sleep(0.2)
    busy = await env.api("POST", f"/conversations/{conv_id}/messages", json={"text": "another"})
    assert busy.status_code == 409 and busy.json()["detail"]["code"] == "run_active"
    assert (await env.api("POST", f"/runs/{run_id}/cancel")).status_code == 200
    run = await env.wait_run(run_id, "cancelled")
    assert run["status"] == "cancelled"
    # The connection learns about the cancellation a moment after the run's status changes; under load that moment
    # can be long, so wait for it (the property tested is unchanged: the connection must be cancelled).
    for _ in range(100):
        if fake.cancelled:
            break
        await asyncio.sleep(0.05)
    assert fake.cancelled
    assert "run.cancelled" in types(await env.events(run_id))
    assert (await env.api("POST", f"/runs/{run_id}/cancel")).status_code == 409  # already finished


async def test_connection_failure_fails_the_run_with_its_code(env: Env) -> None:
    fake = ScriptedConnection([ConnectionFailure("endpoint_error", "The endpoint answered 500.")])
    agent = await setup_agent(env, fake)
    _, run_id = await run_chat(env, agent)
    run = await env.wait_run(run_id)
    assert run["status"] == "failed" and run["error"] == {
        "code": "endpoint_error",
        "message": "The endpoint answered 500.",
    }
    assert {"agent.failed", "run.failed"} <= set(types(await env.events(run_id)))


async def test_recoverable_failure_pauses_and_resume_continues(env: Env) -> None:
    fake = ScriptedConnection(
        [ConnectionFailure("SESSION_EXPIRED", "Your session has expired."), "back again"], kind="local"
    )
    agent = await setup_agent(env, fake)
    _, run_id = await run_chat(env, agent)
    run = await env.wait_run(run_id)
    assert run["status"] == "paused"
    assert (
        next(e for e in await env.events(run_id) if e["event_type"] == "run.paused")["payload"]["reason"]
        == "session_expired"
    )
    assert (await env.api("POST", f"/runs/{run_id}/resume", json={})).status_code == 200
    final = await env.wait_run(run_id, "completed")
    assert final["output"] == "back again"
    assert "run.resumed" in types(await env.events(run_id))


async def test_uncertain_submission_needs_explicit_confirmation_to_resend(env: Env) -> None:
    fake = ScriptedConnection(
        [ConnectionFailure("UNCERTAIN_SUBMISSION", "The page reloaded.", uncertain=True), "second try"]
    )
    agent = await setup_agent(env, fake)
    _, run_id = await run_chat(env, agent)
    assert (await env.wait_run(run_id))["status"] == "paused"
    blocked = await env.api("POST", f"/runs/{run_id}/resume", json={})
    assert blocked.status_code == 409 and "delivered" in blocked.json()["detail"]["message"]
    assert (await env.api("GET", f"/runs/{run_id}")).json()["run"]["status"] == "paused"  # nothing was resent
    assert len(fake.requests) == 1
    assert (await env.api("POST", f"/runs/{run_id}/resume", json={"resend": True})).status_code == 200
    final = await env.wait_run(run_id, "completed")
    assert final["output"] == "second try"
    keys = [r.idempotency_key for r in fake.requests]
    assert len(keys) == 2 and keys[0] != keys[1]  # an explicit resend uses a new idempotency key


async def test_runtime_declares_unsupported_operations(env: Env) -> None:
    caps = await env.c.runtime.capabilities()
    assert caps.pause is False and caps.resume and caps.cancel and caps.native_tools and caps.text_action_protocol
    with pytest.raises(UnsupportedOperation):
        await env.c.runtime.pause("run_x")


async def test_secrets_never_reach_events(env: Env) -> None:
    fake = ScriptedConnection([action("calculator", expression="1+1"), "FINAL: ok"])
    agent = await setup_agent(env, fake, tools=["calculator"])
    _, run_id = await run_chat(env, agent)
    await env.wait_run(run_id)
    blob = json.dumps(await env.events(run_id))
    assert env.token not in blob


async def test_an_uncertain_prompt_can_be_recovered_under_the_same_key_without_sending_it_again(env: Env) -> None:
    lost = ConnectionFailure("UNCERTAIN_SUBMISSION", "The tab disconnected.", uncertain=True)
    fake = ScriptedConnection([lost, "the answer read from the page"], kind="browser_session")
    agent = await setup_agent(env, fake, tools=[])
    _, run_id = await run_chat(env, agent)
    assert (await env.wait_run(run_id))["status"] == "paused"

    r = await env.api("POST", f"/runs/{run_id}/resume", json={"recover": True})
    assert r.status_code == 200, r.text
    run = await env.wait_run(run_id)
    assert run["status"] == "completed" and run["output"] == "the answer read from the page"
    first, second = fake.requests
    assert second.recover and not first.recover
    assert second.idempotency_key == first.idempotency_key and second.messages == first.messages
