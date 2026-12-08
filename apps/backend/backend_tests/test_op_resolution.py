"""Resolving an operation whose outcome is unknown: confirmed success, confirmed failure and an authorised replay are
three different decisions (MOCK provider; nothing real is contacted)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest
from app.connections.base import ConnectionFailure, GenerationChunk, GenerationRequest
from app.services import external_ops as ext
from app.workforce.context import MissionCtx, call_role

from .conftest import Env, add_user, owner_org_id
from .fakes_team import FuncConnection
from .team_helpers import detail, make_team, new_mission


class Recorder(FuncConnection):
    """A provider that cannot recognise a repeat ('unsafe'): every send is a real, countable delivery."""

    delivery = "unsafe"

    def __init__(self) -> None:
        super().__init__(lambda *_: "the answer", 0)
        self.sends: list[str | None] = []

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        self.sends.append(request.idempotency_key)
        yield GenerationChunk(text="fresh answer")


async def setup(env: Env) -> tuple[Recorder, MissionCtx, str]:
    t = await make_team(env, coders=1)
    conn = Recorder()

    async def build(_s: Any, _row: Any) -> Recorder:
        return conn

    env.c.workforce.d.build_connection = build
    m = await new_mission(env, t["team"]["id"])  # waits for the plan approval: nothing else is sent
    for _ in range(200):
        if (await detail(env, m["id"]))["mission"]["status"] == "awaiting_plan_approval":
            break
        await asyncio.sleep(0.05)
    ctx = await env.c.workforce._load(m["id"])
    ctx.call_retry_wait_s = 0
    conn.sends.clear()
    return conn, ctx, m["id"]


async def unknown_model_call(env: Env, ctx: MissionCtx, purpose: str) -> str:
    """A model call that was interrupted: recorded as started, then blocked (so: unknown)."""
    org = ctx.organization_id
    key = f"model:{ctx.mission_id}:{purpose}"
    kw: dict[str, Any] = {
        "organization_id": org,
        "key": key,
        "kind": "model_call",
        "target": "c",
        "idempotency": "none",
    }
    await ext.begin(env.c.db, input_value="hello", **kw)  # the prompt the interrupted call was sending
    assert (await ext.begin(env.c.db, input_value="hello", **kw)).action == "blocked"
    rows = (await env.api("GET", "/external-operations?status=unknown")).json()["operations"]
    return next(r["id"] for r in rows if r["key"] == key)


async def resolve(env: Env, op_id: str, **body: Any) -> Any:
    return await env.api("POST", f"/external-operations/{op_id}/resolve", json=body)


async def send(env: Env, ctx: MissionCtx, purpose: str) -> str:
    member = ctx.manager
    assert member is not None
    return await call_role(env.c.workforce.d, ctx, member, "hello", purpose=purpose)


async def test_a_confirmed_success_without_an_answer_never_dispatches_and_invents_nothing(env: Env) -> None:
    conn, ctx, mid = await setup(env)
    op = await unknown_model_call(env, ctx, "probe:1")
    # a risky operation needs a real explanation
    assert (await resolve(env, op, outcome="succeeded")).status_code == 422
    assert (await resolve(env, op, outcome="succeeded", note="ok")).status_code == 422
    ok = await resolve(env, op, outcome="succeeded", note="saw the message in the chat window")
    assert ok.status_code == 200 and ok.json()["status"] == "succeeded"
    for _ in range(3):  # asking again, even after the caller "used" it, still never reaches the provider
        with pytest.raises(ConnectionFailure) as exc:
            await send(env, ctx, "probe:1")
        assert exc.value.code == "result_unavailable" and not exc.value.uncertain
        await ext.settle(env.c.db, organization_id=ctx.organization_id, key=f"model:{ctx.mission_id}:probe:1")
    assert conn.sends == []
    await env.api("POST", f"/missions/{mid}/cancel")


async def test_a_confirmed_success_with_the_answer_returns_exactly_that_answer(env: Env) -> None:
    conn, ctx, mid = await setup(env)
    op = await unknown_model_call(env, ctx, "probe:2")
    ok = await resolve(env, op, outcome="succeeded", note="copied from the chat window", result="  The real answer. ")
    assert ok.status_code == 200
    assert await send(env, ctx, "probe:2") == "  The real answer. "
    assert await send(env, ctx, "probe:2") == "  The real answer. "  # and again: still no dispatch
    assert conn.sends == []
    await env.api("POST", f"/missions/{mid}/cancel")


async def test_a_confirmed_failure_makes_the_next_request_an_ordinary_first_attempt(env: Env) -> None:
    conn, ctx, mid = await setup(env)
    op = await unknown_model_call(env, ctx, "probe:3")
    ok = await resolve(env, op, outcome="failed", note="the chat shows nothing was posted")
    assert ok.status_code == 200 and ok.json()["status"] == "failed"
    assert await send(env, ctx, "probe:3") == "fresh answer"
    assert len(conn.sends) == 1
    await env.api("POST", f"/missions/{mid}/cancel")


async def test_a_replay_is_a_separate_explicit_decision_with_safeguards(env: Env) -> None:
    conn, ctx, mid = await setup(env)
    op = await unknown_model_call(env, ctx, "probe:4")
    note = "could not tell if it was posted; accept a duplicate"
    assert (await resolve(env, op, outcome="replay", note=note)).status_code == 422  # not confirmed
    assert (await resolve(env, op, outcome="replay", note="try again", confirm_replay=True)).status_code == 422
    assert (await resolve(env, op, outcome="replay", confirm_replay=True)).status_code == 422
    with pytest.raises(ConnectionFailure) as exc:  # nothing authorised yet: still blocked
        await send(env, ctx, "probe:4")
    assert exc.value.code == "outcome_unknown" and conn.sends == []
    ok = await resolve(env, op, outcome="replay", note=note, confirm_replay=True)
    assert ok.status_code == 200 and ok.json()["status"] == "replay"
    assert await send(env, ctx, "probe:4") == "fresh answer"  # exactly one more dispatch
    assert len(conn.sends) == 1
    again = (await env.api("GET", "/external-operations?limit=500")).json()["operations"]
    row = next(r for r in again if r["key"].endswith("probe:4"))
    assert row["status"] == "succeeded" and row["attempts"] == 2
    audit = (await env.api("GET", "/audit?limit=100")).json()["entries"]
    assert any(a["action"] == "external_op.replay_authorized" for a in audit)
    await env.api("POST", f"/missions/{mid}/cancel")


async def test_a_replay_authorisation_is_used_up_by_one_dispatch(env: Env) -> None:
    _conn, ctx, mid = await setup(env)
    op = await unknown_model_call(env, ctx, "probe:5")
    await resolve(env, op, outcome="replay", note="the first copy may be lost; resend once", confirm_replay=True)

    class Boom(Recorder):
        async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
            self.sends.append(request.idempotency_key)
            raise ConnectionFailure("link_lost", "dropped", uncertain=True)
            yield GenerationChunk(text="")  # pragma: no cover

    boom = Boom()

    async def build(_s: Any, _row: Any) -> Boom:
        return boom

    env.c.workforce.d.build_connection = build
    with pytest.raises(ConnectionFailure):
        await send(env, ctx, "probe:5")
    assert len(boom.sends) == 1
    with pytest.raises(ConnectionFailure) as exc:  # unknown again: blocked, the permission does not stay open
        await send(env, ctx, "probe:5")
    assert exc.value.code == "outcome_unknown" and len(boom.sends) == 1
    await env.api("POST", f"/missions/{mid}/cancel")


async def test_tool_calls_follow_the_same_three_decisions(env: Env) -> None:
    org = await owner_org_id(env)

    async def blocked(key: str) -> str:
        kw: dict[str, Any] = {
            "organization_id": org,
            "key": key,
            "kind": "tool_call",
            "target": "shell",
            "idempotency": "none",
        }
        await ext.begin(env.c.db, **kw)
        assert (await ext.begin(env.c.db, **kw)).action == "blocked"
        rows = (await env.api("GET", "/external-operations?status=unknown")).json()["operations"]
        return next(r["id"] for r in rows if r["key"] == key)

    async def begin(key: str) -> Any:
        return await ext.begin(
            env.c.db, organization_id=org, key=key, kind="tool_call", target="shell", idempotency="none"
        )

    done = await blocked("tool:r:done")
    assert (await resolve(env, done, outcome="succeeded")).status_code == 422  # a tool needs a note
    assert (await resolve(env, done, outcome="succeeded", note="x", result="text")).status_code == 422
    assert (
        await resolve(env, done, outcome="succeeded", note="the file exists on disk", result="x")
    ).status_code == 422
    assert (await resolve(env, done, outcome="succeeded", note="the file exists on disk")).status_code == 200
    got = await begin("tool:r:done")
    assert got.action == "confirmed" and got.output["result_unavailable"] is True
    await ext.settle(env.c.db, organization_id=org, key="tool:r:done")
    assert (await begin("tool:r:done")).action == "confirmed"  # never "used up" into a new dispatch

    failed = await blocked("tool:r:failed")
    assert (await resolve(env, failed, outcome="failed", note="listed the directory: not there")).status_code == 200
    assert (await begin("tool:r:failed")).action == "run"

    replay = await blocked("tool:r:replay")
    r = await resolve(
        env, replay, outcome="replay", note="cannot verify; running it again is acceptable", confirm_replay=True
    )
    assert r.status_code == 200
    first = await begin("tool:r:replay")
    assert first.action == "run" and first.attempts == 2
    assert (await begin("tool:r:replay")).action == "blocked"  # started again, not finished: unknown again


async def test_only_owners_and_admins_resolve_and_only_unknown_operations(env: Env) -> None:
    conn, ctx, mid = await setup(env)
    op = await unknown_model_call(env, ctx, "probe:6")
    org = await owner_org_id(env)
    for role in ("member", "viewer"):
        who = await add_user(env, email=f"{role}@example.com", role=role, org_id=org)
        r = await env.api(
            "POST",
            f"/external-operations/{op}/resolve",
            headers=who,
            json={"outcome": "failed", "note": "I checked and nothing happened"},
        )
        assert r.status_code == 403
    assert (await resolve(env, op, outcome="maybe", note="whatever happened here")).status_code == 422
    assert (await resolve(env, op, outcome="failed", note="I checked and nothing happened")).status_code == 200
    assert (await resolve(env, op, outcome="failed", note="I checked and nothing happened")).status_code == 409
    assert conn.sends == []
    await env.api("POST", f"/missions/{mid}/cancel")


async def session_rows(s: Any, key: str) -> list[Any]:
    from app.db.models import ExternalOperation
    from sqlalchemy import select

    return list((await s.execute(select(ExternalOperation).where(ExternalOperation.op_key == key))).scalars())


async def test_a_manual_restart_cannot_replay_an_operation_that_is_still_unknown(env: Env) -> None:
    """A restart gives the task calls a new identity, so it is refused until the owner decided about the old one."""
    from app.db.models import Task
    from app.services import external_ops as ext_ops

    from .team_helpers import drive

    t = await make_team(env, limits={"max_replans": 0})
    m = await new_mission(env, t["team"]["id"], objective="Build it [fail-always]", auto_approve_plan=True)
    d = await drive(env, m["id"])
    failed = next(x for x in d["tasks"] if x["status"] == "failed")
    org = await owner_org_id(env)
    kw: dict[str, Any] = {
        "organization_id": org,
        "key": f"model:{m['id']}:{failed['id']}:older-unknown",
        "kind": "model_call",
        "target": "c",
        "idempotency": "none",
        "mission_id": m["id"],
        "task_id": failed["id"],
    }
    await ext_ops.begin(env.c.db, input_value="x", **kw)
    assert (await ext_ops.begin(env.c.db, input_value="x", **kw)).action == "blocked"  # now: unknown
    url = f"/missions/{m['id']}/tasks/{failed['id']}"
    refused = await env.api("POST", f"{url}/retry")
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "unresolved_operations"
    async with env.c.db.session() as s:
        task = await s.get(Task, failed["id"])
        assert task is not None and task.status == "failed" and task.restarts == 0  # nothing changed
        [op] = await session_rows(s, f"model:{m['id']}:{failed['id']}:older-unknown")
        assert op.status == "unknown"  # and the old record was not touched
    # once the owner has decided it was NOT done, the restart is allowed and runs under a new identity
    resolved = await resolve(env, op.id, outcome="failed", note="nothing was sent, I checked the provider")
    assert resolved.status_code == 200
    assert (await env.api("POST", f"{url}/retry")).status_code == 200
    async with env.c.db.session() as s:
        task = await s.get(Task, failed["id"])
        assert task is not None and task.restarts == 1
        [old] = await session_rows(s, f"model:{m['id']}:{failed['id']}:older-unknown")
        # the earlier operation is still there with its whole history: a new identity erased nothing
        assert old.id == op.id and old.status == "failed" and old.resolved_by
        assert [h["status"] for h in old.history][-1] == "failed" and len(old.history) >= 3
