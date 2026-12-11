"""A success belongs to the connection that really answered, in conversations and in missions alike.

The Ollama adapter is the real class talking to a fake HTTP transport; the simulator is the built-in demo model.
No real provider is contacted."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from app.connections.base import ConnectionCapabilities, ConnectionFailure
from app.connections.demo import DemoConnection
from app.connections.ollama import OllamaConnection
from app.db.models import ExternalOperation, Mission, Run
from app.workforce.context import call_role
from sqlalchemy import select

from .conftest import Env
from .test_op_resolution import setup
from .test_provider_status import conn, overview

PATHS = ["conversation", "mission"]


def ollama(cid: str, behaviour: str) -> OllamaConnection:
    def handler(request: httpx.Request) -> httpx.Response:
        if behaviour == "down":
            raise httpx.ConnectError("refused", request=request)
        if behaviour == "500":
            return httpx.Response(500)
        text = "" if behaviour == "empty" else "FINAL: from ollama"
        lines = [{"message": {"content": text}}, {"done": True}]
        return httpx.Response(200, content="\n".join(json.dumps(x) for x in lines).encode())

    return OllamaConnection(cid, "m", client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


class Simulator(DemoConnection):
    """The demo model, declaring the same tool support as Ollama so that the failover does not skip it."""

    async def capabilities(self) -> ConnectionCapabilities:
        return (await super().capabilities()).model_copy(update={"native_tool_calling": "not_verified"})


async def ask(env: Env, path: str, primary: str, spare: str) -> str:
    """One model request through the chosen path, by an agent on Ollama with ``spare`` configured as its fallback.
    Returns the id of the run it belongs to."""
    built = env.built  # type: ignore[attr-defined]
    ids = env.ids  # type: ignore[attr-defined]
    if path == "mission":
        _conn, ctx, _mid = await setup(env)
        member = ctx.manager
        assert member is not None
        member.spec = {**member.spec, "connection_id": ids[primary], "fallback_connection_ids": [ids[spare]]}
        ctx.call_retries = 0

        async def build(_s: Any, row: Any) -> Any:
            return built[row.id]

        env.c.workforce.d.build_connection = build
        await call_role(env.c.workforce.d, ctx, member, "hello", purpose="attr:1")
        return ctx.run_id

    async def for_run(_s: Any, run: Any, _hint: Any) -> Any:
        return built[run.connection_id]

    async def by_id(_s: Any, _run: Any, cid: str, _hint: Any) -> Any:
        return built[cid]

    env.c.runtime.deps.resolve_connection = for_run
    env.c.runtime.deps.resolve_by_id = by_id
    agent = await env.make_agent(name="Asker", connection_id=ids[primary], fallback_connection_ids=[ids[spare]])
    _, run_id = await env.chat(agent["id"], "hello")
    await env.wait_run(run_id)
    return run_id


async def connections(env: Env, **behaviour: str) -> None:
    """Rows named after the keys; value: how the Ollama behind it behaves, or ``simulator``."""
    env.built, env.ids = {}, {}  # type: ignore[attr-defined]
    for name, how in behaviour.items():
        if how == "simulator":
            row = await conn(env, name)
            env.built[row["id"]] = Simulator(row["id"], 0)  # type: ignore[attr-defined]
        else:
            row = await conn(env, name, kind="local", model="m")
            env.built[row["id"]] = ollama(row["id"], how)  # type: ignore[attr-defined]
        env.ids[name] = row["id"]  # type: ignore[attr-defined]


async def counts(env: Env, name: str) -> tuple[int, int]:
    row = (await overview(env))[name]
    return row["worked"]["successes"], row["simulated"]["successes"]


async def recorded(env: Env, path: str, run_id: str) -> tuple[str | None, str | None]:
    """(primary, who answered) as written in the database."""
    async with env.c.db.session() as s:
        if path == "conversation":
            run = await s.get(Run, run_id)
            assert run is not None and run.status == "completed", run and run.error
            return run.connection_id, run.answered_by
        q = select(ExternalOperation).where(ExternalOperation.op_key.like("model:%:attr:1"))
        op = (await s.execute(q)).scalar_one()
        return op.target, op.answered_by


@pytest.mark.parametrize("path", PATHS)
async def test_ollama_down_and_a_demo_fallback_is_never_a_real_ollama_success(env: Env, path: str) -> None:
    await connections(env, Ollama="down", Spare="simulator")
    run_id = await ask(env, path, "Ollama", "Spare")
    assert await counts(env, "Ollama") == (0, 0)
    assert await counts(env, "Spare") == (0, 1)  # counted, as simulated, under the one that answered
    ids = env.ids  # type: ignore[attr-defined]
    assert await recorded(env, path, run_id) == (ids["Ollama"], ids["Spare"])  # the primary is still on record


@pytest.mark.parametrize("path", PATHS)
async def test_a_real_alternate_that_answered_gets_the_success(env: Env, path: str) -> None:
    await connections(env, Ollama="down", Alternate="ok")
    run_id = await ask(env, path, "Ollama", "Alternate")
    assert await counts(env, "Ollama") == (0, 0)
    assert await counts(env, "Alternate") == (1, 0)
    ids = env.ids  # type: ignore[attr-defined]
    assert await recorded(env, path, run_id) == (ids["Ollama"], ids["Alternate"])


@pytest.mark.parametrize("path", PATHS)
async def test_a_successful_ollama_answer_is_an_ollama_success(env: Env, path: str) -> None:
    await connections(env, Ollama="ok", Spare="simulator")
    run_id = await ask(env, path, "Ollama", "Spare")
    assert await counts(env, "Ollama") == (1, 0)
    assert await counts(env, "Spare") == (0, 0)
    ids = env.ids  # type: ignore[attr-defined]
    assert await recorded(env, path, run_id) == (ids["Ollama"], ids["Ollama"])


@pytest.mark.parametrize("path", PATHS)
async def test_a_failed_ollama_request_then_fallback_credits_only_the_fallback(env: Env, path: str) -> None:
    await connections(env, Ollama="500", Alternate="ok")
    await ask(env, path, "Ollama", "Alternate")
    assert await counts(env, "Ollama") == (0, 0)
    assert await counts(env, "Alternate") == (1, 0)


async def test_when_the_fallback_fails_too_nobody_is_credited(env: Env) -> None:
    await connections(env, Ollama="500", Alternate="down")
    with pytest.raises(ConnectionFailure):
        await ask(env, "mission", "Ollama", "Alternate")
    assert await counts(env, "Ollama") == (0, 0) and await counts(env, "Alternate") == (0, 0)


@pytest.mark.parametrize("path", PATHS)
async def test_an_empty_answer_is_not_a_success(env: Env, path: str) -> None:
    await connections(env, Ollama="empty", Spare="simulator")
    if path == "mission":  # the call itself now fails, with its own code, instead of returning an empty string
        with pytest.raises(ConnectionFailure) as exc:
            await ask(env, path, "Ollama", "Spare")
        assert exc.value.code == "EMPTY_MODEL_RESPONSE"
    else:
        await ask(env, path, "Ollama", "Spare")
    assert await counts(env, "Ollama") == (0, 0) and await counts(env, "Spare") == (0, 0)


async def test_a_missions_own_run_is_not_a_second_success_for_the_managers_connection(env: Env) -> None:
    _conn, _ctx, mid = await setup(env)
    before = {n: r["simulated"]["successes"] for n, r in (await overview(env)).items()}
    async with env.c.db.session() as s:
        mission = await s.get(Mission, mid)
        assert mission is not None
        run = await s.get(Run, mission.run_id)
        assert run is not None and run.connection_id  # it does carry the manager's connection
        run.status, run.output = "completed", "the mission summary"
        await s.commit()
    assert {n: r["simulated"]["successes"] for n, r in (await overview(env)).items()} == before
