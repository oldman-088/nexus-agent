"""An Ollama answer counts only when Ollama says it is finished, and a request in doubt goes nowhere else.

The real adapter talks to a fake HTTP transport, so every break happens at an exact point. No Ollama is contacted."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from app.connections.base import ChatMessage, ConnectionFailure, GenerationRequest
from app.connections.failover import FailoverConnection
from app.connections.ollama import OllamaConnection
from app.db.models import ExternalOperation
from app.workforce.context import call_role
from sqlalchemy import select

from .conftest import Env
from .team_helpers import detail, drive, new_mission
from .test_op_resolution import setup
from .test_provider_attribution import connections, counts
from .test_provider_routing import mixed_team

PART = {"message": {"content": "half an ans"}}
DONE = {"done": True, "prompt_eval_count": 4, "eval_count": 2}


def line(event: dict[str, Any]) -> bytes:
    return json.dumps(event).encode() + b"\n"


class Broken(httpx.AsyncByteStream):
    """Sends the given bytes, then the connection breaks."""

    def __init__(self, data: bytes, error: type[httpx.TransportError]) -> None:
        self.data, self.error = data, error

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self.data
        raise self.error("broken")


class Server:
    """A fake Ollama that plays one behaviour per request, and the last one from then on."""

    def __init__(self, *plays: Any) -> None:
        self.plays = list(plays)
        self.requests = 0

    def connection(self, cid: str = "o") -> OllamaConnection:
        def handler(request: httpx.Request) -> httpx.Response:
            self.requests += 1
            play = self.plays.pop(0) if len(self.plays) > 1 else self.plays[0]
            if isinstance(play, type) and issubclass(play, httpx.TransportError):
                raise play("failed", request=request)
            if isinstance(play, int):
                return httpx.Response(play)
            if isinstance(play, httpx.AsyncByteStream):
                return httpx.Response(200, stream=play)
            return httpx.Response(200, content=play)

        return OllamaConnection(cid, "m", client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def request() -> GenerationRequest:
    return GenerationRequest(messages=[ChatMessage(role="user", content="hi")])


async def failure(conn: Any) -> tuple[ConnectionFailure, str]:
    """The failure of one request, and whatever text arrived before it."""
    text = ""
    with pytest.raises(ConnectionFailure) as exc:
        async for chunk in conn.stream(request()):
            assert chunk.result is None  # a broken answer never produces a final result
            text += chunk.text
    return exc.value, text


async def test_a_completed_stream_is_a_result() -> None:
    server = Server(line({"message": {"content": "Hel"}}) + line({"message": {"content": "lo"}}) + line(DONE))
    out = await server.connection().generate(request())
    assert out.content == "Hello" and out.usage == {"input_tokens": 4, "output_tokens": 2}


@pytest.mark.parametrize(
    ("body", "code"),
    [
        (line(PART), "ollama_incomplete"),  # the stream just ends
        (line(PART) + line({"done": False}), "ollama_incomplete"),
        (line(PART) + line({"done": "true"}), "ollama_incomplete"),  # only a real boolean says it is finished
        (b"", "ollama_incomplete"),  # nothing at all
        (line(PART) + b"{not json\n" + line(DONE), "ollama_bad_response"),
        (line(PART) + b"[1, 2]\n" + line(DONE), "ollama_bad_response"),
    ],
    ids=["eof-before-done", "done-false", "done-as-text", "empty", "malformed-json", "not-an-object"],
)
async def test_an_answer_that_never_finished_properly_is_in_doubt(body: bytes, code: str) -> None:
    exc, _ = await failure(Server(body).connection())
    assert exc.code == code and exc.uncertain
    with pytest.raises(ConnectionFailure):  # and the non-streaming call returns no partial text either
        await Server(body).connection().generate(request())


@pytest.mark.parametrize("before", [b"", line(PART)], ids=["at-once", "after-partial-output"])
async def test_an_error_reported_by_ollama_is_a_confirmed_failure(before: bytes) -> None:
    exc, _ = await failure(Server(before + line({"error": "model ran out of memory"})).connection())
    assert exc.code == "ollama_error" and "out of memory" in exc.message
    assert not exc.uncertain  # Ollama itself says it did not produce the answer


@pytest.mark.parametrize("error", [httpx.ReadError, httpx.RemoteProtocolError, httpx.ReadTimeout])
async def test_a_connection_that_breaks_after_partial_output_is_in_doubt(error: type[httpx.TransportError]) -> None:
    exc, text = await failure(Server(Broken(line(PART), error)).connection())
    assert text == "half an ans" and exc.uncertain


@pytest.mark.parametrize(
    ("play", "uncertain"),
    [
        (httpx.ConnectError, False),  # never connected: certainly not sent
        (httpx.ConnectTimeout, False),
        (500, False),  # Ollama answered with a refusal
        (404, False),
        (302, False),
        (httpx.ReadTimeout, True),  # sent, no answer
        (httpx.RemoteProtocolError, True),
        (httpx.WriteError, True),  # broke while sending: part of it may have arrived
    ],
)
async def test_what_a_failure_means_depends_on_whether_the_request_left(play: Any, uncertain: bool) -> None:
    exc, _ = await failure(Server(play).connection())
    assert exc.uncertain is uncertain


async def test_a_request_in_doubt_is_never_sent_to_the_fallback_even_on_a_second_try() -> None:
    primary, spare = Server(line(PART)[:0], httpx.ConnectError), Server(line(DONE))

    async def build() -> OllamaConnection:
        return spare.connection("spare")

    path = FailoverConnection(primary.connection("primary"), [("spare", build)])
    first, _ = await failure(path)
    assert first.uncertain
    second, _ = await failure(path)  # now the primary cannot even be reached: normally that would fail over
    assert not second.uncertain and primary.requests == 2 and spare.requests == 0


async def test_a_conversation_pauses_and_saves_no_answer(env: Env) -> None:
    await connections(env, Ollama="ok", Spare="ok")
    primary, spare = Server(line(PART)), Server(line({"message": {"content": "FINAL: spare"}}) + line(DONE))
    wire(env, primary, spare)
    ids = env.ids  # type: ignore[attr-defined]
    agent = await env.make_agent(name="Asker", connection_id=ids["Ollama"], fallback_connection_ids=[ids["Spare"]])
    conv_id, run_id = await env.chat(agent["id"], "hello")
    run = await env.wait_run(run_id)
    assert run["status"] == "paused" and not run["output"]
    paused = next(e for e in await env.events(run_id) if e["event_type"] == "run.paused")
    assert paused["payload"]["reason"] == "uncertain_submission"
    messages = (await env.api("GET", f"/conversations/{conv_id}")).json()["messages"]
    assert [m["role"] for m in messages] == ["user"]  # the half answer was not stored as the agent's reply
    assert primary.requests == 1 and spare.requests == 0
    assert await counts(env, "Ollama") == (0, 0) and await counts(env, "Spare") == (0, 0)


def wire(env: Env, primary: Server, spare: Server) -> None:
    ids = env.ids  # type: ignore[attr-defined]
    built = {ids["Ollama"]: primary.connection(ids["Ollama"]), ids["Spare"]: spare.connection(ids["Spare"])}
    env.built.update(built)  # type: ignore[attr-defined]

    async def for_run(_s: Any, run: Any, _hint: Any) -> Any:
        return built[run.connection_id]

    async def by_id(_s: Any, _run: Any, cid: str, _hint: Any) -> Any:
        return built[cid]

    async def build(_s: Any, row: Any) -> Any:
        return built[row.id]

    env.c.runtime.deps.resolve_connection = for_run
    env.c.runtime.deps.resolve_by_id = by_id
    env.c.workforce.d.build_connection = build


@pytest.mark.parametrize("retries", [0, 2])
async def test_a_mission_call_records_unknown_and_stays_on_the_same_provider(env: Env, retries: int) -> None:
    _conn, ctx, _mid = await setup(env)
    await connections(env, Ollama="ok", Spare="ok")
    primary, spare = Server(line(PART)[:0], httpx.ConnectError), Server(line(DONE))
    wire(env, primary, spare)
    member = ctx.manager
    assert member is not None
    ids = env.ids  # type: ignore[attr-defined]
    member.spec = {**member.spec, "connection_id": ids["Ollama"], "fallback_connection_ids": [ids["Spare"]]}
    ctx.call_retries, ctx.call_retry_wait_s = retries, 0.0
    with pytest.raises(ConnectionFailure):
        await call_role(env.c.workforce.d, ctx, member, "hello", purpose="doubt:1")
    assert spare.requests == 0
    q = select(ExternalOperation).where(ExternalOperation.op_key.like("model:%:doubt:1"))
    async with env.c.db.session() as s:
        op = (await s.execute(q)).scalar_one()
    assert op.status != "succeeded" and op.output is None and op.answered_by is None
    if retries == 0:
        assert op.status == "unknown"
        # the same operation again, with the primary unreachable: still not offered to the fallback
        with pytest.raises(ConnectionFailure):
            await call_role(env.c.workforce.d, ctx, member, "hello", purpose="doubt:1")
        assert spare.requests == 0 and primary.requests == 2


async def test_a_task_in_doubt_is_set_aside_not_handed_to_others_and_not_replanned(env: Env) -> None:
    maybe_sent = ConnectionFailure("ollama_incomplete", "The answer ended early.", uncertain=True)
    team, _ids, _conns = await mixed_team(env, a_fail=maybe_sent)
    limits = {"call_retries": 0, "recovery_backoff_s": 600}  # no check comes due while the test looks
    m = await new_mission(env, team["id"], auto_approve_plan=True, limits=limits)
    d = await drive(env, m["id"], until=("completed", "failed", "cancelled", "recovering"))
    assert d["mission"]["status"] == "recovering" and d["mission"]["summary"] is None, d["mission"]
    after = await detail(env, m["id"])
    [doubt] = [t for t in after["tasks"] if t["status"] == "unresolved"]
    assert doubt["attempts"] == 1 and after["mission"]["replans"] == 0
    assert any(t["status"] == "completed" for t in after["tasks"])  # the independent work went on
