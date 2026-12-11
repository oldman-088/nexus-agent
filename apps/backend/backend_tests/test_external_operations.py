"""External operations are never repeated on a guess (MOCK models and tools; the bridge's own key handling is
covered by the bridge's tests, and no real provider is involved here)."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from app.connections.base import ConnectionFailure
from app.db.models import ExternalOperation
from app.services import external_ops as ext
from app.tools.registry import ToolDef
from app.workforce import prompts as P
from sqlalchemy import select

from .conftest import Env, owner_org_id
from .fakes import ScriptedConnection
from .team_helpers import drive, new_mission
from .test_provider_routing import Kind, conn_row
from .test_runtime import action, setup_agent


async def ops(env: Env, **q: str) -> list[dict[str, Any]]:
    qs = "&".join(f"{k}={v}" for k, v in q.items())
    return (await env.api("GET", f"/external-operations?{qs}")).json()["operations"]  # type: ignore[no-any-return]


def counting_tool(env: Env, name: str, behaviour: str = "ok") -> list[int]:
    """Replace a built-in tool with one that counts how often it really ran."""
    calls: list[int] = []

    async def handler(args: dict[str, Any], _ctx: Any) -> dict[str, Any]:
        calls.append(1)
        if behaviour == "slow":
            await asyncio.sleep(5)
        return {"done": True, "n": len(calls)}

    gateway = env.c.runtime.deps.gateway
    old = gateway._tools[name]
    gateway._tools[name] = ToolDef(
        name,
        old.description,
        old.input_schema,
        handler,
        requires_approval=False,
        risk=old.risk,
        timeout_s=0.3 if behaviour == "slow" else 5,
    )
    return calls


async def test_a_tool_with_side_effects_is_recorded_with_its_outcome(env: Env) -> None:
    calls = counting_tool(env, "file_write")
    fake = ScriptedConnection([action("file_write", path="a.txt", content="x"), "FINAL: ok"])
    agent = await setup_agent(env, fake, tools=["file_write"])
    _, run_id = await env.chat(agent["id"], "go")
    await env.wait_run(run_id)
    rows = await ops(env, run_id=run_id)
    assert len(calls) == 1 and len(rows) == 1
    assert rows[0]["kind"] == "tool_call" and rows[0]["target"] == "file_write" and rows[0]["status"] == "succeeded"
    assert rows[0]["attempts"] == 1 and [h["status"] for h in rows[0]["history"]] == ["started", "succeeded"]


async def test_read_only_tools_are_not_put_in_the_ledger(env: Env) -> None:
    fake = ScriptedConnection([action("calculator", expression="2+2"), "FINAL: 4"])
    agent = await setup_agent(env, fake, tools=["calculator"])
    _, run_id = await env.chat(agent["id"], "go")
    await env.wait_run(run_id)
    assert await ops(env, run_id=run_id) == []


async def test_a_tool_that_timed_out_is_unknown_and_is_not_run_again(env: Env) -> None:
    calls = counting_tool(env, "file_write", "slow")
    fake = ScriptedConnection([action("file_write", path="a.txt", content="x"), "FINAL: ok"])
    agent = await setup_agent(env, fake, tools=["file_write"])
    _, run_id = await env.chat(agent["id"], "go")
    await env.wait_run(run_id)
    [row] = await ops(env, run_id=run_id)
    assert row["status"] == "unknown" and len(calls) == 1  # it may have worked: not "failed"
    audit = (await env.api("GET", "/audit?limit=100")).json()["entries"]
    assert any(a["action"] == "external_op.unknown" for a in audit)


async def test_a_repeat_of_a_call_whose_outcome_is_unknown_is_blocked_until_the_owner_decides(env: Env) -> None:
    org = await owner_org_id(env)
    key = "tool:run_x:call_1"
    first = await ext.begin(
        env.c.db, organization_id=org, key=key, kind="tool_call", target="shell", idempotency="none"
    )
    assert first.action == "run"
    # the process died here: the call started and nothing was recorded
    again = await ext.begin(
        env.c.db, organization_id=org, key=key, kind="tool_call", target="shell", idempotency="none"
    )
    assert again.action == "blocked"
    [row] = await ops(env, status="unknown")
    assert row["key"] == key and row["attempts"] == 1  # never counted as a second attempt
    still = await ext.begin(
        env.c.db, organization_id=org, key=key, kind="tool_call", target="shell", idempotency="none"
    )
    assert still.action == "blocked"
    bad = await env.api("POST", f"/external-operations/{row['id']}/resolve", json={"outcome": "maybe"})
    assert bad.status_code == 422
    ok = await env.api(
        "POST",
        f"/external-operations/{row['id']}/resolve",
        json={"outcome": "failed", "note": "checked: nothing changed"},
    )
    assert ok.status_code == 200 and ok.json()["status"] == "failed" and ok.json()["resolved_by"]
    retry = await ext.begin(
        env.c.db, organization_id=org, key=key, kind="tool_call", target="shell", idempotency="none"
    )
    assert retry.action == "run" and retry.attempts == 2  # now it is safe, and it is counted
    audit = (await env.api("GET", "/audit?limit=100")).json()["entries"]
    assert {"external_op.unknown", "external_op.resolve"} <= {a["action"] for a in audit}


async def test_an_owner_confirmed_success_is_replayed_not_repeated(env: Env) -> None:
    org = await owner_org_id(env)
    key = "tool:run_y:call_1"
    await ext.begin(env.c.db, organization_id=org, key=key, kind="tool_call", target="shell", idempotency="none")
    await ext.begin(env.c.db, organization_id=org, key=key, kind="tool_call", target="shell", idempotency="none")
    [row] = await ops(env, status="unknown")
    assert (  # a risky operation is not resolved without saying what was checked
        await env.api("POST", f"/external-operations/{row['id']}/resolve", json={"outcome": "succeeded"})
    ).status_code == 422
    assert (
        await env.api(
            "POST",
            f"/external-operations/{row['id']}/resolve",
            json={"outcome": "succeeded", "note": "checked: the change is there"},
        )
    ).status_code == 200
    got = await ext.begin(env.c.db, organization_id=org, key=key, kind="tool_call", target="shell", idempotency="none")
    assert got.action == "confirmed" and got.output["resolved_by_owner"] is True and got.output["result_unavailable"]
    assert (
        await env.api("POST", f"/external-operations/{row['id']}/resolve", json={"outcome": "failed"})
    ).status_code == 409


async def test_a_provider_with_idempotency_or_a_stateless_one_may_be_asked_again_with_the_same_key(env: Env) -> None:
    org = await owner_org_id(env)
    for kind in ("provider", "stateless"):
        key = f"model:m:t:1:{kind}"
        await ext.begin(env.c.db, organization_id=org, key=key, kind="model_call", target="c", idempotency=kind)
        again = await ext.begin(env.c.db, organization_id=org, key=key, kind="model_call", target="c", idempotency=kind)
        assert again.action == "run" and again.attempts == 2


async def test_a_recorded_answer_is_replayed_until_it_has_been_used(env: Env) -> None:
    org = await owner_org_id(env)
    key = "model:m:t:1"
    await ext.begin(env.c.db, organization_id=org, key=key, kind="model_call", target="c", idempotency="provider")
    await ext.finish(env.c.db, organization_id=org, key=key, status="succeeded", output="the answer")
    again = await ext.begin(
        env.c.db, organization_id=org, key=key, kind="model_call", target="c", idempotency="provider"
    )
    assert again.action == "replay" and again.output == "the answer"  # no second delivery
    await ext.settle(env.c.db, organization_id=org, key=key)
    fresh = await ext.begin(
        env.c.db, organization_id=org, key=key, kind="model_call", target="c", idempotency="provider"
    )
    assert fresh.action == "run"  # the old answer was used: this is a new request that merely reuses the key


async def test_a_mission_records_every_model_call_and_settles_them(env: Env) -> None:
    from .team_helpers import make_team

    t = await make_team(env, coders=1)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True)
    d = await drive(env, m["id"])
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    rows = await ops(env, mission_id=m["id"])
    assert rows and all(
        r["kind"] == "model_call" and r["status"] == "succeeded" and r["idempotency"] == "stateless" for r in rows
    )
    async with env.c.db.session() as s:
        stored = list(
            (await s.execute(select(ExternalOperation).where(ExternalOperation.mission_id == m["id"]))).scalars()
        )
    import re

    worker_calls = [r for r in stored if re.fullmatch(r"model:mis_\w+:task_\w+:\d+", r.op_key)]
    assert worker_calls and all(r.settled for r in worker_calls)  # the attempt used its answer
    # every other call (plan, review, summary...) is recorded under its own purpose; an answer nobody used yet stays
    # replayable, so a resumed mission gets the same answer instead of asking the provider again
    assert {r.op_key.split(":")[2].split(":")[0] for r in stored if r not in worker_calls} >= {"plan", "review"}


async def test_a_provider_that_cannot_recognise_a_repeat_is_never_resent_after_an_uncertain_delivery(env: Env) -> None:
    """An 'unsafe' provider (its kind is unknown): an uncertain send is not repeated, and the operation says so."""
    from .team_helpers import make_team

    t = await make_team(env, coders=1)
    sent: list[str] = []

    class Unsafe(Kind):
        delivery = "unsafe"

        def _reply(self, user: str, system: str) -> str:
            if "Coder" in (system.splitlines()[0] if system else ""):
                sent.append(P.field(user, "Task title"))
                raise ConnectionFailure("bridge_timeout", "No answer; the prompt may have arrived.", uncertain=True)
            return super()._reply(user, system)

    cid = await conn_row(env, "u")
    conn = Unsafe(cid, "custom")

    async def build(_s: Any, _r: Any) -> Unsafe:
        return conn

    env.c.workforce.d.build_connection = build
    m = await new_mission(
        env,
        t["team"]["id"],
        auto_approve_plan=True,
        limits={"max_replans": 0, "max_retries": 0, "call_retry_wait_s": 0, "recovery_backoff_s": 0},
    )
    d = await drive(env, m["id"], wait_s=60, until=("completed", "failed", "cancelled", "needs_intervention"))
    # the independent tasks are still tried; nothing can check them, so the owner is asked
    assert d["mission"]["status"] == "needs_intervention", d["mission"]
    assert len(sent) == 2 and len(set(sent)) == 2  # each task sent once, never again
    await env.c.recovery.tick(now=time.time() + 3600)
    assert len(sent) == 2
    unknown = await ops(env, mission_id=m["id"], status="unknown")
    assert len(unknown) == 2
    assert {(o["idempotency"], o["error"]["code"]) for o in unknown} == {("none", "bridge_timeout")}


async def test_after_an_uncertain_delivery_a_provider_with_keys_is_asked_again_with_the_same_key(env: Env) -> None:
    from app.connections.demo import DemoConnection

    from .team_helpers import make_team

    t = await make_team(env, coders=1)
    seen: list[tuple[str, str]] = []  # (who, idempotency key) of every worker request

    class Keyed(DemoConnection):
        delivery = "idempotent_key"
        dropped = False

        async def stream(self, request: Any) -> Any:
            who = request.messages[0].content.splitlines()[0]
            if "Coder" in who:
                seen.append((who, str(request.idempotency_key)))
                if not Keyed.dropped:
                    Keyed.dropped = True
                    raise ConnectionFailure("stream_ended", "The stream ended early.", uncertain=True)
            async for chunk in super().stream(request):
                yield chunk

    cid = await conn_row(env, "k")
    conn = Keyed(cid, 5)

    async def build(_s: Any, _r: Any) -> Keyed:
        return conn

    env.c.workforce.d.build_connection = build
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True, limits={"call_retry_wait_s": 0})
    d = await drive(env, m["id"], wait_s=90)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    first = [k for _, k in seen][:2]
    assert len(first) == 2 and first[0] == first[1]  # the resend used the same key: the bridge returns the original
    assert not first[0].endswith(":r1")
