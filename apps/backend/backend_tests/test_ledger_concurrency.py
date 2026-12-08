"""The ledger under concurrency and crash recovery; the agent retry policy over model-call resends (MOCK)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest
from app.connections.base import ConnectionFailure, GenerationChunk, GenerationRequest
from app.db.models import ExternalOperation
from app.services import external_ops as ext
from app.workforce.context import call_role
from sqlalchemy import select

from .conftest import Env, owner_org_id
from .test_op_resolution import Recorder, resolve, setup


class Scripted(Recorder):
    """Answers each send by the script: 'ok', 'drop' (never reached the provider) or 'unsure' (may have arrived)."""

    def __init__(self, script: list[str], mode: str = "provider", epoch: str | None = "e1") -> None:
        super().__init__()
        self.script, self.mode, self.epoch = list(script), mode, epoch

    async def guarantee(self) -> tuple[str, str | None]:
        return self.mode, self.epoch

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        self.sends.append(request.idempotency_key)
        step = self.script.pop(0) if self.script else "ok"
        if step == "drop":
            raise ConnectionFailure("link_lost", "never reached the provider", retryable=True)
        if step == "unsure":
            raise ConnectionFailure("link_lost", "may have arrived", uncertain=True)
        yield GenerationChunk(text="answer")


async def use(env: Env, conn: Scripted) -> None:
    async def build(_s: Any, _row: Any) -> Scripted:
        return conn

    env.c.workforce.d.build_connection = build


async def rows_of(env: Env, key: str) -> list[ExternalOperation]:
    async with env.c.db.session() as s:
        return list((await s.execute(select(ExternalOperation).where(ExternalOperation.op_key == key))).scalars())


# ------------------------------------------------------------------------------------------ M5: concurrency
async def test_twelve_callers_creating_one_unsafe_operation_get_exactly_one_run(env: Env) -> None:
    org = await owner_org_id(env)
    kw: dict[str, Any] = {
        "organization_id": org,
        "key": "race:1",
        "kind": "tool_call",
        "target": "t",
        "idempotency": "none",
    }
    got = await asyncio.gather(*(ext.begin(env.c.db, input_value="x", **kw) for _ in range(12)))
    assert sorted(g.action for g in got) == ["blocked"] * 11 + ["run"]
    assert len(await rows_of(env, "race:1")) == 1
    [row] = await rows_of(env, "race:1")
    assert row.attempts == 1  # the callers that were refused are not counted as attempts


async def test_twelve_callers_on_a_safe_provider_each_get_their_own_attempt_number(env: Env) -> None:
    org = await owner_org_id(env)
    kw: dict[str, Any] = {
        "organization_id": org,
        "key": "race:2",
        "kind": "model_call",
        "target": "c",
        "idempotency": "provider",
    }
    got = await asyncio.gather(*(ext.begin(env.c.db, input_value="x", epoch="e1", **kw) for _ in range(12)))
    assert all(g.action == "run" for g in got)
    assert sorted(g.attempts for g in got) == list(range(1, 13))  # no two callers took the same step
    [row] = await rows_of(env, "race:2")
    assert row.attempts == 12


async def test_an_authorised_replay_is_taken_by_exactly_one_of_two_concurrent_callers(env: Env) -> None:
    conn, ctx, mid = await setup(env)
    org = ctx.organization_id
    key = f"model:{ctx.mission_id}:race:3"
    kw: dict[str, Any] = {
        "organization_id": org,
        "key": key,
        "kind": "model_call",
        "target": "c",
        "idempotency": "none",
    }
    await ext.begin(env.c.db, input_value="hello", **kw)
    await ext.begin(env.c.db, input_value="hello", **kw)  # unknown
    [op] = [r for r in (await rows_of(env, key))]
    note = "could not tell if it arrived; accept a duplicate"
    assert (await resolve(env, op.id, outcome="replay", note=note, confirm_replay=True)).status_code == 200
    got = await asyncio.gather(*(ext.begin(env.c.db, input_value="hello", **kw) for _ in range(6)))
    assert sorted(g.action for g in got) == ["blocked"] * 5 + ["run"]
    assert conn.sends == []
    await env.api("POST", f"/missions/{mid}/cancel")


# ------------------------------------------------------------------------------------------ M6: the real key
async def test_every_key_an_operation_was_sent_under_is_written_down_before_sending(env: Env) -> None:
    _conn, ctx, mid = await setup(env)
    member = ctx.manager
    assert member is not None
    ctx.call_retries = 3
    scripted = Scripted(["drop", "unsure", "unsure", "unsure"])
    await use(env, scripted)
    with pytest.raises(ConnectionFailure) as exc:
        await call_role(env.c.workforce.d, ctx, member, "hello", purpose="keys:1")
    assert exc.value.uncertain  # it ended in doubt
    base = f"{ctx.mission_id}:keys:1"
    assert scripted.sends[:2] == [base, f"{base}:r1"]  # a dropped send gets the next unused key, then it stays put
    assert set(scripted.sends[1:]) == {f"{base}:r1"}  # after an uncertain delivery: always the SAME key
    [row] = await rows_of(env, f"model:{base}")
    assert row.transport_keys == [base, f"{base}:r1"] and row.epoch == "e1"
    await env.api("POST", f"/missions/{mid}/cancel")


async def test_after_a_crash_an_uncertain_operation_is_resent_under_the_key_it_was_really_sent_with(env: Env) -> None:
    _conn, ctx, mid = await setup(env)
    member = ctx.manager
    assert member is not None
    ctx.call_retries = 1
    first_life = Scripted(["drop", "unsure", "unsure"])
    await use(env, first_life)
    with pytest.raises(ConnectionFailure):
        await call_role(env.c.workforce.d, ctx, member, "hello", purpose="crash:1")
    base = f"{ctx.mission_id}:crash:1"
    assert first_life.sends[-1] == f"{base}:r1"
    # the process is gone; a new one asks again for the same invocation
    second_life = Scripted(["ok"])
    await use(env, second_life)
    assert await call_role(env.c.workforce.d, ctx, member, "hello", purpose="crash:1") == "answer"
    assert second_life.sends == [f"{base}:r1"]  # not the base key, not a fresh one: the bridge can recognise it
    await env.api("POST", f"/missions/{mid}/cancel")


async def test_after_a_confirmed_failure_a_new_attempt_never_reuses_a_key_the_provider_already_failed(env: Env) -> None:
    _conn, ctx, mid = await setup(env)
    member = ctx.manager
    assert member is not None
    ctx.call_retries = 0
    first = Scripted(["drop"])
    await use(env, first)
    with pytest.raises(ConnectionFailure):
        await call_role(env.c.workforce.d, ctx, member, "hello", purpose="fresh:1")
    base = f"{ctx.mission_id}:fresh:1"
    second = Scripted(["ok"])
    await use(env, second)
    assert await call_role(env.c.workforce.d, ctx, member, "hello", purpose="fresh:1") == "answer"
    assert second.sends == [f"{base}:r1"]  # the bridge would answer the base key with the failed request
    await env.api("POST", f"/missions/{mid}/cancel")


# ------------------------------------------------------------------------------------------ M4: the agent's policy
@pytest.mark.parametrize(
    ("policy", "mission_cap", "expected_sends"),
    [
        (None, 2, 3),  # no policy of its own: what the mission allows
        ({"max_retries": 0}, 2, 1),  # the agent asks for none
        ({"max_retries": 1}, 2, 2),
        ({"max_retries": 9}, 2, 3),  # asking for more than the mission allows changes nothing
        ({"retry_on": ["quality"]}, 2, 1),  # a provider failure is not a kind this agent retries
        ({"max_retries": 1}, 0, 1),  # the mission allows none
    ],
)
async def test_the_agents_retry_policy_governs_resends_inside_the_mission_limit(
    env: Env, policy: dict[str, Any] | None, mission_cap: int, expected_sends: int
) -> None:
    _conn, ctx, mid = await setup(env)
    member = ctx.manager
    assert member is not None
    ctx.call_retries = mission_cap
    ctx.call_retry_wait_s = 0
    if policy is not None:
        member.spec = {**member.spec, "retry_policy": policy}
    always_down = Scripted(["drop"] * 10)
    await use(env, always_down)
    with pytest.raises(ConnectionFailure):
        await call_role(env.c.workforce.d, ctx, member, "hello", purpose="policy:1")
    assert len(always_down.sends) == expected_sends
    await env.api("POST", f"/missions/{mid}/cancel")


async def test_an_owner_restart_of_a_task_is_a_new_identity_for_its_model_calls(env: Env) -> None:
    """Restarting resets the attempt counter; the new run must not reuse the old run's key with a different prompt."""
    from app.workforce.task_runner import TaskRunner

    class T:
        id, restarts = "t1", 0

    first = TaskRunner._n(T(), 1)  # type: ignore[arg-type]
    T.restarts = 1
    again = TaskRunner._n(T(), 1)  # type: ignore[arg-type]
    assert first == "1" and again != first  # an old row (restarts 0) keeps exactly the identity it always had
    assert TaskRunner._n(T(), 1) == again  # and a retry inside the same run never changes it
