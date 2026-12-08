"""Crash and recovery of operations that reach outside NEXUS (MOCK providers and tools; no real service is contacted).

Real persistence is used on both sides: the backend's SQLite database, and a provider fake that keeps its keys in
its own SQLite file (standing in for the Browser Bridge's key store). A "crash" is a snapshot of those files taken in
the middle of an operation (what a kill -9 would leave behind); the "restart" is a second application boot on the
snapshot. Waits are on events or on database state, never on fixed sleeps (the only poll loop is bounded)."""

from __future__ import annotations

import asyncio
import dataclasses
import shutil
import sqlite3
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.connections.base import (
    ConnectionFailure,
    GenerationChunk,
    GenerationRequest,
    GenerationResult,
)
from app.core.config import Settings
from app.db.models import ExternalOperation
from app.main import create_app
from app.tools.registry import ToolDef
from app.workforce.context import call_role
from sqlalchemy import select

from .conftest import PASSWORD, Env, fresh_state
from .test_ledger_concurrency import Scripted, rows_of, use
from .test_op_resolution import Recorder, resolve, setup
from .test_workflow_agent_ledger import model_rows
from .test_workflow_safety import write_flow
from .test_workflows import Model, agent_flow, make, start


# ------------------------------------------------------------------------------------------------ fakes
class KeyStore:
    """A provider/bridge key store that really persists: key -> answer, plus an epoch that changes if it is replaced."""

    def __init__(self, path: Path) -> None:
        self.path = path
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE IF NOT EXISTS answers (key TEXT PRIMARY KEY, answer TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")
        db.execute("INSERT OR IGNORE INTO meta VALUES ('epoch', ?)", (uuid.uuid4().hex[:12],))
        db.commit()
        db.close()
        self.executions = 0  # how many times the provider really did the work
        self.deduped = 0  # how many repeats it recognised and answered from its store

    def epoch(self) -> str:
        db = sqlite3.connect(self.path)
        try:
            return str(db.execute("SELECT v FROM meta WHERE k='epoch'").fetchone()[0])
        finally:
            db.close()

    def lookup(self, key: str) -> str | None:
        db = sqlite3.connect(self.path)
        try:
            row = db.execute("SELECT answer FROM answers WHERE key=?", (key,)).fetchone()
            return None if row is None else str(row[0])
        finally:
            db.close()

    def remember(self, key: str, answer: str) -> None:
        db = sqlite3.connect(self.path)
        db.execute("INSERT OR REPLACE INTO answers VALUES (?, ?)", (key, answer))
        db.commit()
        db.close()


class Durable:
    """A provider that recognises a repeated key from its persistent store. ``on_executed`` runs right after the work
    was done and stored, before the acknowledgement: where a lost acknowledgement or a crash is injected."""

    id = "durable"
    kind = "custom"
    delivery = "idempotent_key"

    def __init__(self, store: KeyStore, on_executed: Any = None) -> None:
        self.store, self.on_executed = store, on_executed
        self.sent: list[str | None] = []

    async def guarantee(self) -> tuple[str, str | None]:
        return "provider", self.store.epoch()

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        self.sent.append(request.idempotency_key)
        key = request.idempotency_key or ""
        known = self.store.lookup(key)
        if known is not None:
            self.store.deduped += 1
            yield GenerationChunk(text=known)
            return
        self.store.executions += 1
        answer = "done:" + request.messages[-1].content
        self.store.remember(key, answer)
        if self.on_executed is not None:
            await self.on_executed()
        yield GenerationChunk(text=answer)

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        text = "".join([c.text async for c in self.stream(request)])
        return GenerationResult(content=text)


def lose_ack_once() -> Any:
    state = {"lost": False}

    async def hook() -> None:
        if not state["lost"]:
            state["lost"] = True
            raise ConnectionFailure("ack_lost", "the answer never came back", uncertain=True)

    return hook


# -------------------- 1. lost acknowledgement
async def test_a_lost_acknowledgement_on_a_provider_that_recognises_keys_is_resent_under_the_same_key(env: Env) -> None:
    _conn, ctx, mid = await setup(env)
    member = ctx.manager
    assert member is not None
    ctx.call_retries = 2
    ctx.call_retry_wait_s = 0
    store = KeyStore(env.state_dir / "provider.db")
    provider = Durable(store, on_executed=lose_ack_once())

    async def build(_s: Any, _row: Any) -> Durable:
        return provider

    env.c.workforce.d.build_connection = build
    answer = await call_role(env.c.workforce.d, ctx, member, "hello", purpose="ack:1")
    assert answer == "done:hello"
    assert store.executions == 1 and store.deduped == 1  # it reached the provider once; the repeat was recognised
    assert len(provider.sent) == 2 and provider.sent[0] == provider.sent[1]  # the SAME key, not a fresh identity
    [row] = await rows_of(env, f"model:{ctx.mission_id}:ack:1")
    assert row.status == "succeeded" and row.transport_keys == [provider.sent[0]]
    await env.api("POST", f"/missions/{mid}/cancel")


async def test_a_lost_acknowledgement_on_a_provider_that_cannot_recognise_repeats_is_never_resent(env: Env) -> None:
    _conn, ctx, mid = await setup(env)
    member = ctx.manager
    assert member is not None
    ctx.call_retries = 3
    ctx.call_retry_wait_s = 0
    blind = Scripted(["unsure"], mode="none", epoch=None)  # the request may have arrived; nobody can tell
    await use(env, blind)
    with pytest.raises(ConnectionFailure) as first:
        await call_role(env.c.workforce.d, ctx, member, "hello", purpose="ack:2")
    assert first.value.uncertain and len(blind.sends) == 1
    [row] = await rows_of(env, f"model:{ctx.mission_id}:ack:2")
    assert row.status == "unknown"  # not "failed"
    # asking again (a retry by the engine, a restart of the worker) must not send it
    with pytest.raises(ConnectionFailure) as again:
        await call_role(env.c.workforce.d, ctx, member, "hello", purpose="ack:2")
    assert again.value.code == "outcome_unknown" and len(blind.sends) == 1
    await env.api("POST", f"/missions/{mid}/cancel")


# ------------------------------------------------------------------------------------------------ two-boot harness
@dataclasses.dataclass
class Crash:
    settings: Settings  # the state at the moment of the "kill"
    store_path: Path
    run_id: str
    headers: dict[str, str]


def snapshot(source: Settings, store: Path, into: Path) -> tuple[Settings, Path]:
    """What a kill -9 leaves on disk: a consistent copy of the backend database and of the provider's key store."""
    state = into / "state"
    shutil.copytree(source.state_dir, state, ignore=shutil.ignore_patterns("nexus.db*"))
    for src, dst in ((source.state_dir / "nexus.db", state / "nexus.db"), (store, into / "provider.db")):
        a = sqlite3.connect(src)
        b = sqlite3.connect(dst)
        a.backup(b)  # the sqlite online-backup API copies committed pages only, like the file after a crash
        b.close()
        a.close()
    return dataclasses.replace(source, state_dir=state), into / "provider.db"


async def boot_and_crash(tmp_path: Path, template_db: Path, build_flow: Any, hold: asyncio.Event) -> Crash:
    """Boot 1: start a run, wait until the outside work has been done but its result is not yet recorded, snapshot."""
    settings = fresh_state(tmp_path / "one", template_db)
    store_path = tmp_path / "one" / "provider.db"
    app = create_app(settings, migrate=False)
    headers: dict[str, str] = {}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client,
    ):
        env = Env(app, app.state.c, client, "", headers, settings.state_dir)
        body = {"email": "o@example.com", "password": PASSWORD, "display_name": "O", "organization_name": "A"}
        r = await client.post("/api/v1/auth/setup", json=body)
        headers.update(Authorization=f"Bearer {r.json()['access_token']}")
        run_id = await build_flow(env, store_path)
        await hold_reached(hold)
        snap_settings, snap_store = snapshot(settings, store_path, tmp_path / "two")
        hold.set()  # let boot 1 finish its own shutdown; it no longer matters
    return Crash(snap_settings, snap_store, run_id, headers)


_reached: dict[int, asyncio.Event] = {}


async def hold_reached(hold: asyncio.Event) -> None:
    await _reached.setdefault(id(hold), asyncio.Event()).wait()


def mark_reached(hold: asyncio.Event) -> None:
    _reached.setdefault(id(hold), asyncio.Event()).set()


async def boot_two(crash: Crash, install: Any) -> tuple[Any, Any]:
    """Boot 2 on the snapshot. Returns after the resume has settled (paused, failed or completed)."""
    app = create_app(crash.settings, migrate=False)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client,
    ):
        env = Env(app, app.state.c, client, "", crash.headers, crash.settings.state_dir)
        install(env)
        await env.api("POST", f"/runs/{crash.run_id}/resume", json={})
        run: dict[str, Any] = {}
        for _ in range(200):
            run = (await env.api("GET", f"/workflow-runs/{crash.run_id}")).json()["run"]
            if run["status"] in ("failed", "completed", "paused"):
                break
            await asyncio.sleep(0.05)
        ops = await model_rows(env)
        tool_ops = [r for r in (await env.api("GET", "/external-operations?limit=500")).json()["operations"]]
        return run, (ops, tool_ops)


# -------------------- 2. backend + bridge restart
async def flow_with_durable_model(
    tmp_path: Path, template_db: Path, wipe_store_before_boot_two: bool
) -> dict[str, Any]:
    hold = asyncio.Event()
    holder: dict[str, Any] = {}

    async def build_flow(env: Env, store_path: Path) -> str:
        store = KeyStore(store_path)
        holder["store1"] = store

        async def after_executing() -> None:
            mark_reached(hold)  # the provider did the work and stored the key...
            await hold.wait()  # ...and the acknowledgement never gets back: the process is "killed" here

        model_provider = Durable(store, on_executed=after_executing)
        wf = await agent_flow(env, Model())  # (this helper installs its own fake; ours replaces it right after)
        env.c.workflows.services.build_connection = lambda _s, _r: _ret(model_provider)
        return await start(env, wf, "hello")

    crash = await boot_and_crash(tmp_path, template_db, build_flow, hold)
    store2_path = crash.store_path
    if wipe_store_before_boot_two:
        store2_path.unlink()  # the bridge's database was lost: its keys are gone, and it will invent a new epoch
    store2 = KeyStore(store2_path)
    provider2 = Durable(store2)

    def install(env: Env) -> None:
        env.c.workflows.services.build_connection = lambda _s, _r: _ret(provider2)

    run, (ops, _all) = await boot_two(crash, install)
    return {"run": run, "ops": ops, "store1": holder["store1"], "store2": store2, "provider2": provider2}


async def _ret(value: Any) -> Any:
    return value


async def test_after_backend_and_bridge_restart_together_the_persisted_key_prevents_a_second_dispatch(
    tmp_path: Path, template_db: Path
) -> None:
    out = await flow_with_durable_model(tmp_path, template_db, wipe_store_before_boot_two=False)
    assert out["store1"].executions == 1  # boot 1 did the work, then died before the answer came back
    assert out["store2"].executions == 0 and out["store2"].deduped == 1  # boot 2: recognised, answered from the store
    sent = out["provider2"].sent
    assert len(sent) == 1 and out["store2"].lookup(sent[0]) is not None  # one resend, under the key boot 1 stored
    [op] = out["ops"]
    assert op["status"] == "succeeded" and op["key"].endswith(":0")  # the original identity, not a new one
    assert out["run"]["status"] in ("completed", "waiting_approval")  # the run went on


async def test_if_the_bridge_lost_its_keys_the_resend_is_blocked_instead_of_dispatched_again(
    tmp_path: Path, template_db: Path
) -> None:
    out = await flow_with_durable_model(tmp_path, template_db, wipe_store_before_boot_two=True)
    assert out["store1"].executions == 1
    assert out["store2"].executions == 0 and out["provider2"].sent == []  # nothing was sent: it could be a duplicate
    [op] = out["ops"]
    assert op["status"] == "unknown"  # waits for the owner; not an ordinary failure
    assert out["run"]["status"] == "paused"


# -------------------- 3. worker crash after execution
async def test_a_crash_after_the_side_effect_but_before_the_result_is_saved_never_repeats_the_side_effect(
    tmp_path: Path, template_db: Path
) -> None:
    hold = asyncio.Event()
    effects: list[str] = []

    def install_tool(env: Env, phase: str) -> None:
        async def handler(args: dict[str, Any], _ctx: Any) -> dict[str, Any]:
            effects.append(phase)  # the side effect really happens
            if phase == "one":
                mark_reached(hold)
                await hold.wait()  # killed here: executed, result not yet recorded
            return {"done": True}

        gateway = env.c.runtime.deps.gateway
        old = gateway._tools["file_write"]
        gateway._tools["file_write"] = ToolDef(
            "file_write",
            old.description,
            old.input_schema,
            handler,
            requires_approval=False,
            risk=old.risk,
            timeout_s=30,
        )

    async def build_flow(env: Env, _store: Path) -> str:
        install_tool(env, "one")
        return await start(env, await make(env, write_flow()), "")

    crash = await boot_and_crash(tmp_path, template_db, build_flow, hold)
    assert effects == ["one"]

    async def settle(env: Env) -> dict[str, Any]:
        for _ in range(200):
            run = (await env.api("GET", f"/workflow-runs/{crash.run_id}")).json()["run"]
            if run["status"] in ("failed", "completed", "paused"):
                return run  # type: ignore[no-any-return]
            await asyncio.sleep(0.05)
        raise AssertionError("the run did not settle")

    app = create_app(crash.settings, migrate=False)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client,
    ):
        env = Env(app, app.state.c, client, "", crash.headers, crash.settings.state_dir)
        install_tool(env, "two")
        rows = [r for r in (await env.api("GET", "/external-operations?limit=500")).json()["operations"]]
        [row] = [r for r in rows if r["key"].startswith("workflow:")]
        assert row["status"] == "started"  # exactly what the crash left: begun, never finished
        await env.api("POST", f"/runs/{crash.run_id}/resume", json={})
        run = await settle(env)
        assert run["status"] == "paused" and effects == ["one"]  # the side effect was NOT repeated
        [row] = [
            r
            for r in (await env.api("GET", "/external-operations?limit=500")).json()["operations"]
            if r["key"].startswith("workflow:")
        ]
        assert row["status"] == "unknown" and row["attempts"] == 1  # recoverable: the owner decides
        # the owner looked: it was done. The run continues and still does not run it again.
        assert (
            await resolve(env, row["id"], outcome="succeeded", note="the file is on disk, I looked")
        ).status_code == 200
        await env.api("POST", f"/runs/{crash.run_id}/resume", json={})
        assert (await settle(env))["status"] == "completed" and effects == ["one"]


# -------------------- 4. failover after uncertainty
async def configure_fallback(env: Env, ctx: Any) -> tuple[Any, str]:
    """Give the manager a real second connection row to fall back to; returns (member, fallback connection id)."""
    member = ctx.manager
    assert member is not None
    r = await env.api("POST", "/connections", json={"kind": "custom", "name": "Spare", "config": {"engine": "demo"}})
    spare_id = r.json()["id"]
    member.spec = {**member.spec, "fallback_connection_ids": [spare_id]}
    return member, spare_id


def by_row(primary: Any, spare: Any, spare_id: str) -> Any:
    async def build(_s: Any, row: Any) -> Any:
        return spare if row.id == spare_id else primary

    return build


async def test_failover_cannot_run_an_uncertain_operation_through_another_provider(env: Env) -> None:
    _conn, ctx, mid = await setup(env)
    member, spare_id = await configure_fallback(env, ctx)
    ctx.call_retries = 0
    primary = Scripted(["unsure"], mode="provider", epoch="e1")  # the prompt may have arrived at the primary
    spare = Scripted([], mode="provider", epoch="e1")  # a perfectly good provider: it still must not get this prompt
    env.c.workforce.d.build_connection = by_row(primary, spare, spare_id)
    with pytest.raises(ConnectionFailure) as exc:
        await call_role(env.c.workforce.d, ctx, member, "hello", purpose="fo:1")
    assert exc.value.uncertain
    assert spare.sends == []  # the same logical operation never reached the other provider
    [row] = await rows_of(env, f"model:{ctx.mission_id}:fo:1")
    assert row.status == "unknown"
    # a later attempt of the same operation: resent to the SAME primary under the SAME key, still never to the spare
    primary.script = ["ok"]
    assert await call_role(env.c.workforce.d, ctx, member, "hello", purpose="fo:1") == "answer"
    assert spare.sends == [] and primary.sends[0] == primary.sends[1]
    await env.api("POST", f"/missions/{mid}/cancel")


async def test_a_fallback_that_cannot_recognise_repeats_makes_the_whole_path_unsafe_to_resend(env: Env) -> None:
    _conn, ctx, mid = await setup(env)
    member, spare_id = await configure_fallback(env, ctx)
    ctx.call_retries = 0
    primary = Scripted(["unsure"], mode="provider", epoch="e1")
    spare = Recorder()  # cannot recognise a repeat: the path is only as safe as its weakest member
    env.c.workforce.d.build_connection = by_row(primary, spare, spare_id)
    with pytest.raises(ConnectionFailure):
        await call_role(env.c.workforce.d, ctx, member, "hello", purpose="fo:3")
    primary.script = ["ok"]
    with pytest.raises(ConnectionFailure) as blocked:
        await call_role(env.c.workforce.d, ctx, member, "hello", purpose="fo:3")
    assert blocked.value.code == "outcome_unknown" and len(primary.sends) == 1 and spare.sends == []
    await env.api("POST", f"/missions/{mid}/cancel")


async def test_failover_after_a_confirmed_failure_does_work_so_the_guard_above_is_meaningful(env: Env) -> None:
    _conn, ctx, mid = await setup(env)
    member, spare_id = await configure_fallback(env, ctx)
    ctx.call_retries = 0
    primary = Scripted(["drop"], mode="provider", epoch="e1")  # never reached the primary: a safe failure
    spare = Recorder()
    env.c.workforce.d.build_connection = by_row(primary, spare, spare_id)
    await call_role(env.c.workforce.d, ctx, member, "hello", purpose="fo:2")
    assert len(spare.sends) == 1  # a provably unsent request may be given to the owner's fallback
    await env.api("POST", f"/missions/{mid}/cancel")


# -------------------- priority 2: identity matrix
async def test_identity_survives_every_kind_of_recovery_and_never_erases_history(env: Env) -> None:
    _conn, ctx, mid = await setup(env)
    member = ctx.manager
    assert member is not None
    ctx.call_retries = 2
    ctx.call_retry_wait_s = 0
    base = f"{ctx.mission_id}:matrix:1"
    # automatic retry: a dropped send, then an uncertain one: the key moves once, then stays the same
    flaky = Scripted(["drop", "unsure", "ok"], mode="provider", epoch="e1")
    await use(env, flaky)
    assert await call_role(env.c.workforce.d, ctx, member, "hello", purpose="matrix:1") == "answer"
    assert flaky.sends == [base, f"{base}:r1", f"{base}:r1"]
    [done] = await rows_of(env, f"model:{base}")
    assert done.status == "succeeded"
    # existing SUCCEEDED operation (worker restart, backend restart): the recorded answer is returned, nothing is sent
    again = Scripted([], mode="provider", epoch="e1")
    await use(env, again)
    assert await call_role(env.c.workforce.d, ctx, member, "hello", purpose="matrix:1") == "answer"
    assert again.sends == []
    # existing UNKNOWN operation on a provider with no guarantee: blocked, whatever restarted
    blind = Scripted(["unsure"], mode="none", epoch=None)
    await use(env, blind)
    with pytest.raises(ConnectionFailure):
        await call_role(env.c.workforce.d, ctx, member, "hello", purpose="matrix:2")
    for _restart in range(3):  # worker restart, backend restart, engine retry
        with pytest.raises(ConnectionFailure) as blocked:
            await call_role(env.c.workforce.d, ctx, member, "hello", purpose="matrix:2")
        assert blocked.value.code == "outcome_unknown"
    assert len(blind.sends) == 1
    # bridge restart (new epoch) on an interrupted call: blocked too
    from .test_bridge_guarantee import interrupted

    await interrupted(env, ctx, "matrix:3", "e1")
    fresh_bridge = Scripted(["ok"], mode="provider", epoch="e2")
    await use(env, fresh_bridge)
    with pytest.raises(ConnectionFailure) as lost:
        await call_role(env.c.workforce.d, ctx, member, "hi", purpose="matrix:3")
    assert lost.value.code == "outcome_unknown" and fresh_bridge.sends == []
    # history is intact: every identity above still has its row, and no row was rewritten into another status
    async with env.c.db.session() as s:
        keys = {r.op_key: r.status for r in (await s.execute(select(ExternalOperation))).scalars()}
    assert keys[f"model:{base}"] == "succeeded"
    assert (
        keys[f"model:{ctx.mission_id}:matrix:2"] == "unknown" and keys[f"model:{ctx.mission_id}:matrix:3"] == "unknown"
    )
    await env.api("POST", f"/missions/{mid}/cancel")
