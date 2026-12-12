"""The workflow agent node's model call goes through the external-operation ledger (MOCK models; nothing real runs)."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, ClassVar

from app.connections.base import ConnectionFailure, GenerationRequest, GenerationResult
from app.db.models import OrganizationMember
from sqlalchemy import update

from .conftest import Env, add_user, owner_org_id
from .test_workflows import Model, agent_flow, edge, graph, node, pending, start, template


async def model_rows(env: Env) -> list[dict[str, Any]]:
    got = (await env.api("GET", "/external-operations?limit=500")).json()["operations"]
    return [r for r in got if r["key"].startswith("workflow-model:")]


async def test_the_agent_nodes_call_is_recorded_with_its_answer(env: Env) -> None:
    model = Model()
    run_id = await start(env, await agent_flow(env, model), "hello")
    await pending(env, run_id)
    [row] = await model_rows(env)
    assert row["kind"] == "model_call" and row["status"] == "succeeded" and row["run_id"] == run_id
    assert row["key"].startswith(f"workflow-model:{run_id}:") and len(model.requests) == 1


async def test_an_uncertain_delivery_is_unknown_and_the_owners_resume_is_a_new_identity(env: Env) -> None:
    model = Model(ConnectionFailure("UNCERTAIN_SUBMISSION", "maybe sent", uncertain=True), delivery="unsafe")
    run_id = await start(env, await agent_flow(env, model), "hello")
    assert (await env.wait_run(run_id, "paused"))["status"] == "paused"
    [row] = await model_rows(env)
    assert row["status"] == "unknown" and len(model.requests) == 1  # not an ordinary failure, not sent again
    assert (await env.api("POST", f"/runs/{run_id}/resume", json={"resend": True})).status_code == 200
    await pending(env, run_id)
    assert len(model.requests) == 2 and model.requests[0].idempotency_key != model.requests[1].idempotency_key
    keys = sorted(r["key"] for r in await model_rows(env))
    assert len(keys) == 2 and keys[0].endswith(":0") and keys[1].endswith(":1")  # the history keeps both identities
    old = next(r for r in await model_rows(env) if r["key"].endswith(":0"))
    assert old["status"] == "unknown"  # the first one is never rewritten as a failure


async def test_a_timeout_after_sending_is_unknown_not_a_plain_failure(env: Env) -> None:
    class Slow(Model):
        async def generate(self, request: GenerationRequest) -> GenerationResult:
            self.requests.append(request)
            await asyncio.sleep(5)
            return GenerationResult(content="late")

    model = Slow(delivery="unsafe")
    env.c.workflows.services.step_timeout_s = 0.2
    run_id = await start(env, await agent_flow(env, model), "hello")
    assert (await env.wait_run(run_id, "paused", "failed"))["status"] == "paused"
    [row] = await model_rows(env)
    assert row["status"] == "unknown" and len(model.requests) == 1


async def test_a_person_who_lost_their_rights_cannot_have_a_model_call_sent_for_them(env: Env) -> None:
    model = Model()
    org = await owner_org_id(env)
    member = await add_user(env, email="member@example.com", role="member", org_id=org)
    conn = await env.api("POST", "/connections", json={"kind": "custom", "name": "D", "config": {"engine": "demo"}})
    agent = await env.make_agent(connection_id=conn.json()["id"])

    async def build(_s: Any, _row: Any) -> Any:
        return model

    env.c.workflows.services.build_connection = build
    ag = next(n for n in template("agent_review")["nodes"] if n["type"] == "agent")
    ag = {**ag, "id": "ag", "config": {**ag["config"], "agent_id": agent["id"]}}
    flow = graph(
        [node("start", "start"), node("ok", "human_approval", message="go on?"), ag, node("e", "end", output="done")],
        [edge("start", "ok"), edge("ok", "ag", "approved"), edge("ag", "e")],
    )
    r = await env.api("POST", "/workflows", headers=member, json={"name": "F", "definition": flow})
    assert r.status_code == 201, r.text
    started = await env.api("POST", f"/workflows/{r.json()['id']}/runs", headers=member, json={"input": ""})
    run_id = started.json()["run_id"]
    approval = (await pending(env, run_id))[0]
    async with env.c.db.session() as s:  # removed from the team while the run waits
        await s.execute(update(OrganizationMember).where(OrganizationMember.role == "member").values(role="viewer"))
        await s.commit()
    await env.api("POST", f"/approvals/{approval['id']}/approve", json={})
    for _ in range(100):
        run = (await env.api("GET", f"/workflow-runs/{run_id}")).json()["run"]
        if run["status"] in ("failed", "completed", "paused"):
            break
        await asyncio.sleep(0.1)
    assert run["status"] == "failed" and (run["error"] or {}).get("code") == "forbidden", run
    assert model.requests == [] and await model_rows(env) == []  # nothing was sent, nothing recorded as done


async def crash_and_recover(tmp_path: Path, template_db: Path, delivery: str) -> list[str | None]:
    """Boot 1 sends the prompt and dies with it in flight; boot 2 resumes the run. Returns every key sent."""
    import httpx
    from app.main import create_app

    from .conftest import PASSWORD, fresh_state

    settings = fresh_state(tmp_path, template_db)
    gate = asyncio.Event()

    class Hang(Model):
        async def generate(self, request: GenerationRequest) -> GenerationResult:
            self.requests.append(request)
            await gate.wait()
            return GenerationResult(content="late")

    model = Hang(delivery=delivery)

    async def build(_s: Any, _row: Any) -> Any:
        return model

    headers: dict[str, str] = {}
    run_id = ""
    for boot in (1, 2):
        app = create_app(settings, migrate=False)
        transport = httpx.ASGITransport(app=app)
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client,
        ):
            env = Env(app, app.state.c, client, "", headers, settings.state_dir)
            if boot == 1:
                body = {"email": "o@example.com", "password": PASSWORD, "display_name": "O", "organization_name": "A"}
                r = await client.post("/api/v1/auth/setup", json=body)
                headers.update(Authorization=f"Bearer {r.json()['access_token']}")
                run_id = await start(env, await agent_flow(env, model), "hello")
                while not model.requests:  # noqa: ASYNC110
                    await asyncio.sleep(0.05)
                [row] = await model_rows(env)
                assert row["status"] == "started"  # written down BEFORE the prompt left
            else:
                env.c.workflows.services.build_connection = build
                gate.set()
                await env.api("POST", f"/runs/{run_id}/resume", json={})
                for _ in range(100):
                    run = (await env.api("GET", f"/workflow-runs/{run_id}")).json()["run"]
                    if run["status"] in ("failed", "completed", "paused") or len(model.requests) > 1:
                        break
                    await asyncio.sleep(0.1)
    return [r.idempotency_key for r in model.requests]


async def test_after_a_crash_a_call_that_may_have_left_is_not_sent_again_on_an_unrecognising_provider(
    tmp_path: Path, template_db: Path
) -> None:
    assert len(await crash_and_recover(tmp_path, template_db, "unsafe")) == 1  # it may already have been delivered


async def test_after_a_crash_a_provider_that_recognises_keys_gets_the_same_key_again(
    tmp_path: Path, template_db: Path
) -> None:
    keys = await crash_and_recover(tmp_path, template_db, "idempotent_key")
    assert len(keys) == 2 and keys[0] == keys[1]  # the same identity, so the provider can answer the original


async def test_a_queue_for_the_model_is_not_counted_as_the_model_being_slow(env: Env) -> None:
    """Two runs share a connection that serves one request at a time. Each call takes 2.0 s and a step may take 2.6 s:
    the second run waits for its turn first, and that wait must not use up its 2.6 s."""
    from app.connections.gate import ConnectionGate, GatedConnection

    class Counting(Model):
        inside: ClassVar[int] = 0
        most: ClassVar[int] = 0
        entered: ClassVar[list[float]] = []

        async def generate(self, request: GenerationRequest) -> GenerationResult:
            Counting.inside += 1
            Counting.entered.append(time.monotonic())
            Counting.most = max(Counting.most, Counting.inside)
            try:
                await asyncio.sleep(2.0)
            finally:
                Counting.inside -= 1
            return await super().generate(request)

    model = Counting()
    wf = await agent_flow(env, model)

    async def build(_s: Any, _row: Any) -> Any:
        return GatedConnection(model, shared, configured_limit=1)  # type: ignore[arg-type]

    shared = ConnectionGate()
    env.c.workflows.services.build_connection = build
    env.c.workflows.services.step_timeout_s = 2.6
    first, second = await start(env, wf, "one"), await start(env, wf, "two")
    await pending(env, first)
    await pending(env, second)
    assert Counting.most == 1 and len(model.requests) == 2
    assert Counting.entered[1] - Counting.entered[0] >= 1.9  # the second call really waited for the first
    assert all(r["status"] == "succeeded" for r in await model_rows(env))
