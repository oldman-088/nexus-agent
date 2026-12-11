"""A model that finishes with nothing usable is not a success, and it is never asked again because of it.

The real Ollama adapter talks to a fake HTTP transport (no Ollama is contacted). Three things stay apart: the provider
finished the request (recorded), a usable answer arrived (it did not), and the work is done (so it is not)."""

from __future__ import annotations

from typing import Any

import pytest
from app.connections.base import ConnectionFailure
from app.core.redact import redact
from app.db.models import ExternalOperation
from app.workforce.context import call_role
from app.workforce.task_runner import failure_class
from sqlalchemy import select

from .conftest import Env
from .team_helpers import detail, drive, new_mission
from .test_ollama_stream import DONE, PART, Server, failure, line, request
from .test_op_resolution import setup
from .test_provider_attribution import connections
from .test_provider_routing import Kind, conn_row

THINKING = line({"message": {"thinking": "let me think about this for a while"}})
ANSWER = line({"message": {"content": "- one\n- two"}}) + line(DONE)
EMPTY = line({"message": {"content": ""}}) + line(DONE)
THOUGHT_ONLY = THINKING + THINKING + line(DONE)


# --------------------------------------------------------------- the adapter reports what the provider said
async def test_a_finished_empty_stream_is_reported_as_it_is_not_as_a_failure_of_the_link() -> None:
    out = await Server(EMPTY).connection().generate(request())
    assert out.content == "" and not out.tool_calls and out.reasoning_chars == 0
    assert out.usage == {"input_tokens": 4, "output_tokens": 2}  # the provider did finish, and said what it used


async def test_a_finished_answer_is_still_a_result() -> None:
    out = await Server(ANSWER).connection().generate(request())
    assert out.content == "- one\n- two" and out.reasoning_chars == 0


async def test_a_thinking_only_stream_has_reasoning_but_no_answer() -> None:
    out = await Server(THOUGHT_ONLY).connection().generate(request())
    assert out.content == "" and out.reasoning_chars == 2 * len("let me think about this for a while")


async def test_an_unfinished_stream_is_still_in_doubt_not_empty() -> None:
    exc, _ = await failure(Server(line(PART)).connection())
    assert exc.code == "ollama_incomplete" and exc.uncertain
    exc, _ = await failure(Server(THINKING).connection())  # only thinking, and it never finished
    assert exc.code == "ollama_incomplete" and exc.uncertain


# --------------------------------------------------------------- a direct run
async def _run(env: Env, server: Server, **spec: Any) -> tuple[dict[str, Any], str, str]:
    await connections(env, Ollama="ok")
    cid = env.ids["Ollama"]  # type: ignore[attr-defined]
    conn = server.connection(cid)

    async def for_run(_s: Any, _run: Any, _hint: Any) -> Any:
        return conn

    async def by_id(_s: Any, _run: Any, _cid: str, _hint: Any) -> Any:
        return conn

    env.c.runtime.deps.resolve_connection = for_run
    env.c.runtime.deps.resolve_by_id = by_id
    agent = await env.make_agent(name="Asker", connection_id=cid, **spec)
    conv_id, run_id = await env.chat(agent["id"], "hello")
    return await env.wait_run(run_id), run_id, conv_id


@pytest.mark.parametrize(("body", "thought"), [(EMPTY, False), (THOUGHT_ONLY, True)], ids=["empty", "thinking-only"])
async def test_an_empty_answer_does_not_complete_the_run(env: Env, body: bytes, thought: bool) -> None:
    server = Server(body)
    run, run_id, conv_id = await _run(env, server)
    assert run["status"] == "failed" and run["error"]["code"] == "EMPTY_MODEL_RESPONSE", run
    assert ("only reasoning" in run["error"]["message"]) is thought
    events = {e["event_type"]: e for e in await env.events(run_id)}
    assert "run.completed" not in events and "agent.completed" not in events
    got = events["provider.response.received"]["payload"]  # the request itself did finish, and that is kept
    assert got["chars"] == 0 and got["usable"] is False and got["usage"] == {"input_tokens": 4, "output_tokens": 2}
    assert (got["reasoning_chars"] > 0) is thought
    messages = (await env.api("GET", f"/conversations/{conv_id}")).json()["messages"]
    assert [m["role"] for m in messages] == ["user"]  # an empty reply is not stored as the agent's
    assert server.requests == 1  # and nothing was sent again


async def test_a_usable_answer_still_completes_the_run_and_says_so(env: Env) -> None:
    server = Server(ANSWER)
    run, run_id, _ = await _run(env, server)
    assert run["status"] == "completed" and run["output"] == "- one\n- two"
    got = next(e for e in await env.events(run_id) if e["event_type"] == "provider.response.received")["payload"]
    assert got["usable"] is True and got["chars"] == 11 and server.requests == 1
    # the token counts are readable: they are numbers about use, not credentials
    assert got["usage"] == {"input_tokens": 4, "output_tokens": 2}


async def test_an_empty_answer_is_not_repaired_with_a_second_request(env: Env) -> None:
    """With tools but no native tool calling the runtime normally re-asks when the answer is not in its format."""
    server = Server(EMPTY)
    run, _, _ = await _run(env, server, tools=["calculator"])
    assert run["status"] == "failed" and run["error"]["code"] == "EMPTY_MODEL_RESPONSE"
    assert server.requests == 1


async def test_the_failed_run_is_not_a_run_that_can_be_resent_or_resumed(env: Env) -> None:
    server = Server(EMPTY, ANSWER)  # a second request would get a good answer: it must never be made
    run, run_id, _ = await _run(env, server)
    assert run["status"] == "failed"
    r = await env.api("POST", f"/runs/{run_id}/resume", json={"resend": True})
    assert r.status_code >= 400
    assert server.requests == 1


# --------------------------------------------------------------- a mission call
@pytest.mark.parametrize("retries", [0, 2])
async def test_a_mission_call_with_an_empty_answer_fails_clearly_and_is_not_resent(env: Env, retries: int) -> None:
    _conn, ctx, _mid = await setup(env)
    await connections(env, Ollama="ok")
    server = Server(EMPTY, ANSWER)
    member = ctx.manager
    assert member is not None
    member.spec = {**member.spec, "connection_id": env.ids["Ollama"]}  # type: ignore[attr-defined]
    ctx.call_retries, ctx.call_retry_wait_s = retries, 0.0

    async def build(_s: Any, _row: Any) -> Any:
        return server.connection(env.ids["Ollama"])  # type: ignore[attr-defined]

    env.c.workforce.d.build_connection = build
    with pytest.raises(ConnectionFailure) as exc:
        await call_role(env.c.workforce.d, ctx, member, "hello", purpose="empty:1")
    assert exc.value.code == "EMPTY_MODEL_RESPONSE" and not exc.value.uncertain and not exc.value.retryable
    assert server.requests == 1
    q = select(ExternalOperation).where(ExternalOperation.op_key.like("model:%:empty:1"))
    async with env.c.db.session() as s:
        op = (await s.execute(q)).scalar_one()
    # settled, not in doubt, and not a success: nobody gets "an answer" out of it
    assert op.status == "failed" and op.error["code"] == "EMPTY_MODEL_RESPONSE" and op.answered_by is None


def test_an_empty_answer_is_never_retried_on_its_own() -> None:
    assert failure_class("EMPTY_MODEL_RESPONSE", from_connection=True) == "permanent"


class Silent(Kind):
    """A worker model that finishes and says nothing."""

    def __init__(self, cid: str) -> None:
        super().__init__(cid, "local")
        self.coder_requests = 0

    def _reply(self, user: str, system: str) -> str:
        if "Coder" in (system.splitlines()[0] if system else ""):
            self.coder_requests += 1
            return ""
        return super()._reply(user, system)


async def test_a_mission_whose_workers_answer_nothing_does_not_succeed_or_repeat_itself(env: Env) -> None:
    from .team_helpers import make_team

    t = await make_team(env, coders=1)
    cid = await conn_row(env, "u")
    conn = Silent(cid)

    async def build(_s: Any, _r: Any) -> Silent:
        return conn

    env.c.workforce.d.build_connection = build
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True, limits={"max_replans": 0})  # default retries
    d = await drive(env, m["id"], wait_s=60, until=("completed", "failed", "cancelled", "needs_intervention"))
    assert d["mission"]["status"] == "failed", d["mission"]
    after = await detail(env, m["id"])
    assert not any(x["status"] == "completed" for x in after["tasks"] if x["role"] == "coder")
    failed = [x for x in after["tasks"] if x["status"] == "failed"]
    assert failed and all(x["attempts"] == 1 for x in failed)  # the default would have tried 3 times
    assert all((x.get("error") or {}).get("code") == "EMPTY_MODEL_RESPONSE" for x in failed)
    assert conn.coder_requests == len(failed)  # one request per task, never another


# --------------------------------------------------------------- token counts in events
def test_token_counts_are_kept_and_credentials_are_still_hidden() -> None:
    kept = redact({"usage": {"input_tokens": 4, "output_tokens": 2, "total_tokens": 6}, "max_tokens": 600})
    assert kept == {"usage": {"input_tokens": 4, "output_tokens": 2, "total_tokens": 6}, "max_tokens": 600}
    hidden = redact(
        {
            "access_token": "abc",
            "refresh_token": "abc",
            "token": 123456,  # a number under a secret-looking name is still hidden
            "bridge_token": "abc",
            "output_tokens": "sk-abcdefghijklmnop",  # only a plain number is a count
            "input_tokens": True,
            "password": "x",
            "api_key": "k",
            "nested": {"authorization": "Bearer abcdefgh12345"},
        }
    )
    assert hidden["nested"] == {"authorization": "[redacted]"}
    assert all(v == "[redacted]" for k, v in hidden.items() if k != "nested")
