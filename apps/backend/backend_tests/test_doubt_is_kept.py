"""Once a request may have arrived, only the provider's own verdict on it ends the doubt.

A later send that never gets there (the bridge is down) says nothing about the first one, so the operation must stay
unknown and every resend must use the same key."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
from app.connections.base import ConnectionFailure, GenerationChunk, GenerationRequest
from app.connections.demo import DemoConnection
from app.db.models import ExternalOperation
from app.workforce.context import call_role
from sqlalchemy import select

from .conftest import Env
from .test_op_resolution import setup


def lost() -> ConnectionFailure:
    return ConnectionFailure("stream_ended", "The answer was lost.", uncertain=True)


def down() -> ConnectionFailure:
    return ConnectionFailure("bridge_unavailable", "Not reachable.", retryable=True)


def verdict() -> ConnectionFailure:
    return ConnectionFailure("PROVIDER_ERROR", "The page refused it.", answered=True)


class Keyed(DemoConnection):
    """Recognises keys; plays one failure per send."""

    def __init__(self, *plays: Any) -> None:
        super().__init__("conn_keyed", 0)
        self.plays = list(plays)
        self.sends: list[str | None] = []

    async def guarantee(self) -> tuple[str, str | None]:
        return "provider", "epoch-1"

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        self.sends.append(request.idempotency_key)
        raise self.plays.pop(0) if len(self.plays) > 1 else self.plays[0]
        yield GenerationChunk()  # pragma: no cover


async def attempt(env: Env, conn: Keyed, retries: int) -> tuple[ConnectionFailure, ExternalOperation]:
    _old, ctx, _mission = await setup(env)

    async def build(_s: Any, _row: Any) -> Keyed:
        return conn

    env.c.workforce.d.build_connection = build
    ctx.call_retries = retries
    with pytest.raises(ConnectionFailure) as exc:
        await call_role(env.c.workforce.d, ctx, ctx.workers[0], "hello", purpose="doubt")
    async with env.c.db.session() as s:
        row = (
            await s.execute(select(ExternalOperation).where(ExternalOperation.op_key.endswith(":doubt")))
        ).scalar_one()
    return exc.value, row


async def test_a_resend_that_never_arrives_leaves_the_outcome_unknown(env: Env) -> None:
    conn = Keyed(lost(), down())
    failure, row = await attempt(env, conn, retries=2)
    assert failure.uncertain and row.status == "unknown"
    assert len(conn.sends) == 3 and len(set(conn.sends)) == 1  # never a second key


async def test_resuming_a_doubtful_operation_while_the_provider_is_down_keeps_it_unknown(env: Env) -> None:
    conn = Keyed(lost())
    _old, ctx, _mission = await setup(env)

    async def build(_s: Any, _row: Any) -> Keyed:
        return conn

    env.c.workforce.d.build_connection = build
    ctx.call_retries = 0
    for play in (lost(), down()):
        conn.plays = [play]
        with pytest.raises(ConnectionFailure) as exc:
            await call_role(env.c.workforce.d, ctx, ctx.workers[0], "hello", purpose="doubt")
        assert exc.value.uncertain
    async with env.c.db.session() as s:
        row = (
            await s.execute(select(ExternalOperation).where(ExternalOperation.op_key.endswith(":doubt")))
        ).scalar_one()
    assert row.status == "unknown" and conn.sends[0] == conn.sends[1]


async def test_the_providers_own_verdict_on_the_request_ends_the_doubt(env: Env) -> None:
    conn = Keyed(lost(), verdict())
    failure, row = await attempt(env, conn, retries=1)
    assert not failure.uncertain and row.status == "failed"


async def test_a_request_that_never_left_is_still_an_ordinary_failure(env: Env) -> None:
    conn = Keyed(down())
    failure, row = await attempt(env, conn, retries=0)
    assert not failure.uncertain and row.status == "failed"
