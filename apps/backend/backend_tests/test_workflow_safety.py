"""Workflow tool nodes share the safety net of a chat tool call: authorization at execution time, the ledger of external
operations, unknown outcomes that stay unknown (MOCK tools; nothing external runs)."""

from __future__ import annotations

import asyncio
from typing import Any

from app.db.models import OrganizationMember
from sqlalchemy import update

from .conftest import Env, add_user, owner_org_id
from .test_external_operations import counting_tool
from .test_op_resolution import resolve
from .test_workflows import edge, graph, make, node, pending, start


def write_flow() -> dict[str, Any]:
    return graph(
        [
            node("start", "start"),
            node("w", "tool", tool="file_write", arguments={"path": "a.txt", "content": "x"}),
            node("e", "end", output="done"),
        ],
        [edge("start", "w"), edge("w", "e")],
    )


async def rows(env: Env) -> list[dict[str, Any]]:
    got = (await env.api("GET", "/external-operations?limit=500")).json()["operations"]
    return [r for r in got if r["key"].startswith("workflow:")]


async def test_a_workflow_tool_is_recorded_in_the_ledger_with_its_result(env: Env) -> None:
    calls = counting_tool(env, "file_write")
    run_id = await start(env, await make(env, write_flow()))
    assert (await env.wait_run(run_id))["status"] == "completed"
    [row] = await rows(env)
    assert len(calls) == 1 and row["status"] == "succeeded" and row["target"] == "file_write"
    assert row["key"].startswith(f"workflow:{run_id}:w:") and row["run_id"] == run_id


async def test_a_timeout_leaves_the_outcome_unknown_and_the_run_waits_for_the_owner(env: Env) -> None:
    calls = counting_tool(env, "file_write", "slow")
    env.c.workflows.services.step_timeout_s = 0.2
    run_id = await start(env, await make(env, write_flow()))
    run = await env.wait_run(run_id, "paused", "failed", "completed")
    assert run["status"] == "paused", run  # not an ordinary failure
    [row] = await rows(env)
    assert row["status"] == "unknown" and len(calls) == 1
    # resuming does NOT run it again: it may already have happened
    assert (await env.api("POST", f"/runs/{run_id}/resume", json={})).status_code == 200
    again = await env.wait_run(run_id, "paused", "failed", "completed")
    assert again["status"] == "paused" and len(calls) == 1
    [still] = await rows(env)
    assert still["status"] == "unknown" and still["attempts"] == 1  # never counted as a second attempt


async def test_the_owner_confirming_it_was_done_lets_the_run_continue_without_running_it_again(env: Env) -> None:
    calls = counting_tool(env, "file_write", "slow")
    env.c.workflows.services.step_timeout_s = 0.2
    run_id = await start(env, await make(env, write_flow()))
    await env.wait_run(run_id, "paused")
    [row] = await rows(env)
    ok = await resolve(env, row["id"], outcome="succeeded", note="the file is on disk, I looked")
    assert ok.status_code == 200
    await env.api("POST", f"/runs/{run_id}/resume", json={})
    done = await env.wait_run(run_id, "completed", "failed", "paused")
    assert done["status"] == "completed" and len(calls) == 1


async def test_the_owner_confirming_it_was_not_done_lets_it_run_once_more(env: Env) -> None:
    calls = counting_tool(env, "file_write", "slow")
    env.c.workflows.services.step_timeout_s = 0.2
    run_id = await start(env, await make(env, write_flow()))
    await env.wait_run(run_id, "paused")
    [row] = await rows(env)
    assert (await resolve(env, row["id"], outcome="failed", note="no file on disk, I looked")).status_code == 200
    env.c.workflows.services.step_timeout_s = 5.0
    gateway = env.c.runtime.deps.gateway
    fast = counting_tool(env, "file_write")  # the second try is allowed to finish
    await env.api("POST", f"/runs/{run_id}/resume", json={})
    assert (await env.wait_run(run_id, "completed", "failed", "paused"))["status"] == "completed"
    assert len(calls) == 1 and len(fast) == 1 and gateway is not None
    [after] = await rows(env)
    assert after["status"] == "succeeded" and after["attempts"] == 2


async def test_a_person_who_lost_their_rights_cannot_have_a_tool_run_for_them(env: Env) -> None:
    calls = counting_tool(env, "file_write")
    org = await owner_org_id(env)
    member = await add_user(env, email="member@example.com", role="member", org_id=org)
    gate = graph(
        [
            node("start", "start"),
            node("ok", "human_approval", message="go on?"),
            node("w", "tool", tool="file_write", arguments={"path": "a.txt", "content": "x"}),
            node("e", "end", output="done"),
        ],
        [edge("start", "ok"), edge("ok", "w", "approved"), edge("w", "e")],
    )
    r = await env.api("POST", "/workflows", headers=member, json={"name": "F", "definition": gate})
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
    assert calls == [] and await rows(env) == []  # nothing ran, nothing was recorded as done
    audit = (await env.api("GET", "/audit?limit=100")).json()["entries"]
    assert any(a["action"] == "permission.denied" and a["target_type"] == "workflow_node" for a in audit)
