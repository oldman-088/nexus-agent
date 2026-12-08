"""Workflow engine: validation, versions, node behaviour, approvals, restart, tenancy."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import httpx
from app.connections.base import ConnectionFailure, GenerationRequest, GenerationResult
from app.main import create_app
from app.workflows.definition import TEMPLATES, render, validate

from .conftest import PASSWORD, Env, add_user, fresh_state
from .team_helpers import drive, make_team


def node(nid: str, kind: str, **config: Any) -> dict[str, Any]:
    return {"id": nid, "type": kind, "label": "", "config": config}


def edge(a: str, b: str, branch: str | None = None) -> dict[str, Any]:
    return {"id": f"{a}-{b}-{branch}", "source": a, "target": b, "branch": branch}


def graph(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> dict[str, Any]:
    return {"schema_version": 1, "nodes": nodes, "edges": edges}


def template(key: str) -> dict[str, Any]:
    return next(t["definition"] for t in TEMPLATES if t["key"] == key)


async def make(env: Env, definition: dict[str, Any], name: str = "Flow") -> str:
    r = await env.api("POST", "/workflows", json={"name": name, "definition": definition})
    assert r.status_code == 201, r.text
    return r.json()["id"]  # type: ignore[no-any-return]


async def start(env: Env, wf: str, text: str = "", version: int | None = None) -> str:
    r = await env.api("POST", f"/workflows/{wf}/runs", json={"input": text, "version": version})
    assert r.status_code == 202, r.text
    return r.json()["run_id"]  # type: ignore[no-any-return]


async def state(env: Env, run_id: str) -> dict[str, Any]:
    return (await env.api("GET", f"/workflow-runs/{run_id}")).json()["run"]  # type: ignore[no-any-return]


async def pending(env: Env, run_id: str, count: int = 1) -> list[dict[str, Any]]:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        rows = (await env.api("GET", "/approvals")).json()["approvals"]
        mine = [a for a in rows if a["run_id"] == run_id]
        if len(mine) >= count:
            return mine
        await asyncio.sleep(0.05)
    raise AssertionError(f"no approval; run is {await state(env, run_id)}")


async def types(env: Env, run_id: str) -> list[tuple[str, str]]:
    return [(e["event_type"], str(e["payload"].get("node_id", ""))) for e in await env.events(run_id)]


# ---------------------------------------------------------------- pure rules
def test_every_template_is_valid_once_an_agent_is_chosen() -> None:
    for t in TEMPLATES:
        issues = validate(t["definition"])
        if t["key"] == "agent_review":
            assert [(i.code, i.node_id) for i in issues] == [("config", "draft")]
        else:
            assert issues == [], t["key"]


def test_graph_problems_are_reported_on_the_node() -> None:
    d = graph(
        [node("start", "start"), node("a", "parallel"), node("b", "parallel"), node("lone", "end", output="{{nope}}")],
        [edge("start", "a"), edge("a", "b"), edge("b", "a")],
    )
    found = {(i.code, i.node_id) for i in validate(d)}
    assert {("cycle", "a"), ("cycle", "b"), ("no_input", "lone"), ("unknown_ref", "lone")} <= found


def test_branches_and_node_config_are_checked() -> None:
    d = graph(
        [node("start", "start"), node("c", "condition", left="x", operator="near"), node("e", "end")],
        [edge("start", "c"), edge("c", "e")],
    )
    codes = {i.code for i in validate(d)}
    assert {"bad_branch", "config"} <= codes
    assert validate({"nodes": []})[0].code == "schema"


def test_rendering_substitutes_and_never_evaluates() -> None:
    values = {"a": {"result": 4}, "input": "{{a}}"}
    assert render("{{a.result}} / {{ a }} / {{missing}}", values) == '4 / {"result": 4} / '
    assert render("{{input}}", values) == "{{a}}"  # substituted text is not expanded again


# ---------------------------------------------------------------- drafts and versions
async def test_drafts_may_be_invalid_but_cannot_be_published_or_run(env: Env) -> None:
    wf = await make(env, graph([node("start", "start")], []))
    assert (await env.api("POST", f"/workflows/{wf}/publish", json={})).status_code == 422
    r = await env.api("POST", f"/workflows/{wf}/runs", json={"input": ""})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "invalid_workflow"


async def test_published_versions_do_not_change_and_stale_saves_are_refused(env: Env) -> None:
    d = graph([node("start", "start"), node("e", "end", output="one")], [edge("start", "e")])
    wf = await make(env, d)
    assert (await env.api("POST", f"/workflows/{wf}/publish", json={"note": "v1"})).json() == {"version": 1}
    d["nodes"][1]["config"]["output"] = "two"
    body = {"name": "Flow", "definition": d, "revision": 1}
    assert (await env.api("PUT", f"/workflows/{wf}", json=body)).status_code == 200
    assert (await env.api("PUT", f"/workflows/{wf}", json=body)).json()["detail"]["code"] == "stale_draft"
    old = await start(env, wf, version=1)
    draft = await start(env, wf)
    assert (await env.wait_run(old))["output"] == "one"
    assert (await env.wait_run(draft))["output"] == "two"


# ---------------------------------------------------------------- execution
async def test_parallel_branches_overlap_and_merge(env: Env) -> None:
    wf = await make(env, template("parallel_merge"))
    run_id = await start(env, wf, "6*7")
    done = await env.wait_run(run_id)
    assert done["status"] == "completed", done
    assert '"result": 42' in str(done["output"]) or "'result': 42" in str(done["output"])
    seq = await types(env, run_id)
    first_done = min(seq.index(("workflow.node.completed", n)) for n in ("now", "calc"))
    assert all(seq.index(("workflow.node.started", n)) < first_done for n in ("now", "calc"))
    assert seq[-1] == ("run.completed", "")
    assert seq.index(("workflow.node.started", "join")) > seq.index(("workflow.node.completed", "calc"))


async def test_condition_runs_one_branch_and_marks_the_other_skipped(env: Env) -> None:
    wf = await make(env, template("condition_route"))
    run_id = await start(env, wf, "this is urgent")
    assert (await env.wait_run(run_id))["output"] == "Priority: high"
    nodes = (await state(env, run_id))["nodes"]
    assert nodes["high"]["status"] == "completed" and nodes["normal"]["status"] == "skipped"
    assert nodes["check"]["branch"] == "true"


async def test_a_join_after_a_skipped_branch_still_runs(env: Env) -> None:
    d = graph(
        [
            node("start", "start"),
            node("c", "condition", left="{{input}}", operator="equals", right="yes"),
            node("a", "parallel"),
            node("b", "parallel"),
            node("m", "merge", mode="text"),
            node("e", "end"),
        ],
        [
            edge("start", "c"),
            edge("c", "a", "true"),
            edge("c", "b", "false"),
            edge("a", "m"),
            edge("b", "m"),
            edge("m", "e"),
        ],
    )
    run_id = await start(env, await make(env, d), "yes")
    assert (await env.wait_run(run_id))["status"] == "completed"
    nodes = (await state(env, run_id))["nodes"]
    assert nodes["b"]["status"] == "skipped" and nodes["m"]["status"] == "completed"


async def test_approval_pauses_the_run_and_approve_continues(env: Env) -> None:
    run_id = await start(env, await make(env, template("approval_gate")), "2+3")
    approval = (await pending(env, run_id))[0]
    assert approval["tool"] == "workflow_approval" and approval["input"]["message"] == "Result: 5"
    await env.wait_run(run_id, "waiting_approval")
    assert (await state(env, run_id))["nodes"]["review"]["status"] == "waiting"
    assert (await env.api("POST", f"/approvals/{approval['id']}/approve", json={})).status_code == 200
    done = await env.wait_run(run_id)
    assert done["status"] == "completed" and done["output"] == "Approved: 5"
    seq = await types(env, run_id)
    assert seq.count(("workflow.node.started", "review")) == 1
    assert seq.count(("approval.requested", "")) == 1
    assert seq.count(("workflow.node.started", "calc")) == 1  # earlier nodes are not repeated


async def test_rejection_takes_the_rejected_branch(env: Env) -> None:
    run_id = await start(env, await make(env, template("approval_gate")), "2+3")
    approval = (await pending(env, run_id))[0]
    await env.api("POST", f"/approvals/{approval['id']}/reject", json={"reason": "no"})
    assert (await env.wait_run(run_id))["output"] == "Rejected"


async def test_two_parallel_approvals_are_answered_one_at_a_time(env: Env) -> None:
    d = graph(
        [
            node("start", "start"),
            node("a", "human_approval", message="A"),
            node("b", "human_approval", message="B"),
            node("m", "merge", mode="text"),
            node("e", "end", output="done"),
        ],
        [
            edge("start", "a"),
            edge("start", "b"),
            edge("a", "m", "approved"),
            edge("b", "m", "approved"),
            edge("m", "e"),
        ],
    )
    run_id = await start(env, await make(env, d))
    first, second = await pending(env, run_id, 2)
    await env.api("POST", f"/approvals/{second['id']}/approve", json={})
    # Answering B resumes the graph briefly ("running") and it then waits again for A. How long the resume takes
    # depends on machine load, so wait for the settled state instead of guessing a delay; the run must never finish.
    deadline = time.monotonic() + 15
    while (await state(env, run_id))["status"] != "waiting_approval":
        assert (await state(env, run_id))["status"] == "running", "the run must still be alive and unfinished"
        assert time.monotonic() < deadline, "the run never went back to waiting for the first approval"
        await asyncio.sleep(0.05)
    await env.api("POST", f"/approvals/{first['id']}/approve", json={})
    assert (await env.wait_run(run_id))["output"] == "done"
    assert len([t for t in await types(env, run_id) if t[0] == "approval.requested"]) == 2


async def test_a_failing_node_fails_the_run_with_the_reason(env: Env) -> None:
    run_id = await start(env, await make(env, template("approval_gate")), "not arithmetic")
    done = await env.wait_run(run_id)
    assert done["status"] == "failed" and done["error"]["code"] == "invalid_input"
    assert (await state(env, run_id))["nodes"]["calc"]["status"] == "failed"


async def test_http_request_needs_approval_and_an_allowed_host(env: Env) -> None:
    d = graph(
        [
            node("start", "start"),
            node("h", "http_request", url="http://example.invalid/x", allowed_hosts=["other.host"]),
            node("e", "end"),
        ],
        [edge("start", "h"), edge("h", "e")],
    )
    run_id = await start(env, await make(env, d))
    approval = (await pending(env, run_id))[0]
    assert approval["tool"] == "http_get"
    await env.api("POST", f"/approvals/{approval['id']}/approve", json={})
    done = await env.wait_run(run_id)
    assert done["status"] == "failed" and done["error"]["code"] == "not_allowed"


async def test_subworkflow_runs_a_pinned_version_node_by_node(env: Env) -> None:
    child = await make(
        env,
        graph(
            [
                node("start", "start"),
                node("calc", "tool", tool="calculator", arguments={"expression": "{{input}}"}),
                node("e", "end", output="={{calc.result}}"),
            ],
            [edge("start", "calc"), edge("calc", "e")],
        ),
        "Child",
    )
    await env.api("POST", f"/workflows/{child}/publish", json={})
    parent = graph(
        [
            node("start", "start"),
            node("sub", "subworkflow", workflow_id=child, version=1, input="{{input}}*2"),
            node("e", "end", output="got {{sub}}"),
        ],
        [edge("start", "sub"), edge("sub", "e")],
    )
    run_id = await start(env, await make(env, parent, "Parent"), "21")
    assert (await env.wait_run(run_id))["output"] == "got =42"
    assert "sub/calc" in (await state(env, run_id))["nodes"]
    parent["nodes"][1]["config"]["version"] = 9
    issues = (await env.api("POST", "/workflows/validate", json={"definition": parent})).json()["issues"]
    assert issues[0]["code"] == "unknown_subworkflow" and issues[0]["node_id"] == "sub"


class Model:
    """A fake model connection for agent nodes."""

    id = "fake"
    kind = "custom"

    def __init__(self, fail: ConnectionFailure | None = None, delivery: str = "idempotent_key") -> None:
        self.delivery = delivery  # idempotent_key: the provider recognises a repeated key; unsafe: it cannot
        self.fail = fail
        self.requests: list[GenerationRequest] = []

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        self.requests.append(request)
        if self.fail:
            failure, self.fail = self.fail, None
            raise failure
        return GenerationResult(content="drafted: " + request.messages[-1].content)


async def agent_flow(env: Env, model: Model) -> str:
    conn = await env.api("POST", "/connections", json={"kind": "custom", "name": "Demo", "config": {"engine": "demo"}})
    assert conn.status_code == 201, conn.text
    agent = await env.make_agent(connection_id=conn.json()["id"])

    async def build(_s: Any, _row: Any) -> Any:
        return model

    env.c.workflows.services.build_connection = build
    d = template("agent_review")
    d = graph(
        [
            {**n, "config": {**n["config"], **({"agent_id": agent["id"]} if n["type"] == "agent" else {})}}
            for n in d["nodes"]
        ],
        d["edges"],
    )
    return await make(env, d)


async def test_agent_node_uses_the_agents_instructions(env: Env) -> None:
    model = Model()
    run_id = await start(env, await agent_flow(env, model), "hello")
    approval = (await pending(env, run_id))[0]
    assert approval["input"]["message"].startswith("drafted: ")
    assert "Be brief." in model.requests[0].messages[0].content


async def test_uncertain_delivery_pauses_and_is_sent_again_only_after_resume(env: Env) -> None:
    model = Model(ConnectionFailure("UNCERTAIN_SUBMISSION", "maybe sent", uncertain=True))
    run_id = await start(env, await agent_flow(env, model), "hello")
    assert (await env.wait_run(run_id, "paused"))["status"] == "paused"
    await asyncio.sleep(0.5)
    assert len(model.requests) == 1
    assert (await env.api("POST", f"/runs/{run_id}/resume", json={"resend": True})).status_code == 200
    await pending(env, run_id)
    assert len(model.requests) == 2
    assert model.requests[0].idempotency_key != model.requests[1].idempotency_key


async def test_cancel_expires_the_approval_and_emergency_stop_blocks_new_runs(env: Env) -> None:
    wf = await make(env, template("approval_gate"))
    first = await start(env, wf, "1+1")
    await pending(env, first)
    await env.api("POST", f"/runs/{first}/cancel")
    assert (await env.wait_run(first))["status"] == "cancelled"
    assert (await env.api("GET", "/approvals")).json()["approvals"] == []
    second = await start(env, wf, "1+1")
    await pending(env, second)
    assert (await env.api("POST", "/system/emergency-stop", json={"engaged": True})).status_code == 200
    assert (await env.wait_run(second))["status"] == "cancelled"
    assert (await env.api("POST", f"/workflows/{wf}/runs", json={"input": "1"})).status_code == 423


async def test_other_organizations_and_viewers_are_refused(env: Env) -> None:
    wf = await make(env, template("approval_gate"))
    run_id = await start(env, wf, "1+1")
    other = await add_user(env, email="b@example.com", role="owner")
    for path in (f"/workflows/{wf}", f"/workflows/{wf}/runs", f"/workflow-runs/{run_id}"):
        assert (await env.api("GET", path, headers=other)).status_code == 404, path
    assert (await env.api("POST", f"/workflows/{wf}/runs", json={}, headers=other)).status_code == 404
    org_a = await env.api("GET", "/auth/me")
    viewer = await add_user(env, email="v@example.com", role="viewer", org_id=org_a.json()["organization"]["id"])
    assert (await env.api("GET", f"/workflows/{wf}", headers=viewer)).status_code == 200
    assert (await env.api("POST", f"/workflows/{wf}/runs", json={}, headers=viewer)).status_code == 403
    assert (await env.api("POST", "/workflows", json={"name": "x"}, headers=viewer)).status_code == 403


# ---------------------------------------------------------------- restart
async def test_a_run_waiting_for_approval_survives_a_restart(tmp_path: Path, template_db: Path) -> None:
    settings = fresh_state(tmp_path, template_db)

    async def boot() -> tuple[Any, Any, httpx.AsyncClient]:
        app = create_app(settings, migrate=False)
        ctx = app.router.lifespan_context(app)
        await ctx.__aenter__()
        return app, ctx, httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1")

    app, ctx, client = await boot()
    r = await client.post(
        "/api/v1/auth/setup",
        json={"email": "o@example.com", "password": PASSWORD, "display_name": "O", "organization_name": "A"},
    )
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    env = Env(app, app.state.c, client, "", headers, settings.state_dir)
    run_id = await start(env, await make(env, template("approval_gate")), "20+1")
    approval = (await pending(env, run_id))[0]
    await env.wait_run(run_id, "waiting_approval")
    await client.aclose()
    await ctx.__aexit__(None, None, None)

    app, ctx, client = await boot()
    env = Env(app, app.state.c, client, "", headers, settings.state_dir)
    try:
        assert (await state(env, run_id))["status"] == "waiting_approval"
        await env.api("POST", f"/approvals/{approval['id']}/approve", json={})
        done = await env.wait_run(run_id)
        assert done["status"] == "completed" and done["output"] == "Approved: 21"
        seq = await types(env, run_id)
        assert seq.count(("workflow.node.started", "calc")) == 1
        assert seq.count(("approval.requested", "")) == 1
    finally:
        await client.aclose()
        await ctx.__aexit__(None, None, None)


# ---------------------------------------------------------------- team node, interrupted execution
async def test_team_node_starts_one_mission_and_waits_for_it(env: Env) -> None:
    team = await make_team(env, delay=0)
    d = graph(
        [
            node("start", "start"),
            node("t", "team", team_id=team["team"]["id"], title="Greeter", objective="{{input}}"),
            node("e", "end", output="{{t.status}}"),
        ],
        [edge("start", "t"), edge("t", "e")],
    )
    run_id = await start(env, await make(env, d), "Build a greeting module")
    deadline = time.monotonic() + 10
    while "mission_id" not in (await state(env, run_id))["nodes"].get("t", {}):
        assert time.monotonic() < deadline
        await asyncio.sleep(0.05)
    mission_id = (await state(env, run_id))["nodes"]["t"]["mission_id"]
    await drive(env, mission_id)  # the owner approves the plan and each merge
    assert (await env.wait_run(run_id, "completed", "failed"))["output"] == "completed"
    assert len((await env.api("GET", "/missions")).json()["missions"]) == 1


async def test_a_run_interrupted_while_executing_is_paused_and_resumes_from_the_checkpoint(
    tmp_path: Path, template_db: Path
) -> None:
    settings = fresh_state(tmp_path, template_db)
    gate = asyncio.Event()

    class Slow(Model):
        async def generate(self, request: GenerationRequest) -> GenerationResult:
            self.requests.append(request)
            await gate.wait()
            return GenerationResult(content="late")

    model = Slow()
    app = create_app(settings, migrate=False)
    headers: dict[str, str] = {}
    run_id = ""
    for boot in (1, 2):
        if boot == 2:
            app = create_app(settings, migrate=False)
        transport = httpx.ASGITransport(app=app)
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client,
        ):
            env = Env(app, app.state.c, client, "", headers, settings.state_dir)
            if boot == 1:
                r = await client.post(
                    "/api/v1/auth/setup",
                    json={
                        "email": "o@example.com",
                        "password": PASSWORD,
                        "display_name": "O",
                        "organization_name": "A",
                    },
                )
                headers.update(Authorization=f"Bearer {r.json()['access_token']}")
                run_id = await start(env, await agent_flow(env, model), "hello")
                while not model.requests:  # noqa: ASYNC110
                    await asyncio.sleep(0.05)
            else:

                async def build(_s: Any, _row: Any) -> Any:
                    return model

                env.c.workflows.services.build_connection = build
                assert (await state(env, run_id))["status"] == "paused"
                assert len(model.requests) == 1  # nothing was sent again on its own
                gate.set()
                await env.api("POST", f"/runs/{run_id}/resume", json={})
                await pending(env, run_id)
                assert model.requests[1].idempotency_key == model.requests[0].idempotency_key
                assert (await types(env, run_id)).count(("workflow.node.started", "draft")) == 1


# ---------------------------------------------------------------- approval policies inside workflows
def calculator_flow() -> dict[str, Any]:
    """A tool node on a low-risk tool that the workflow author marked 'require approval'."""
    return graph(
        [
            node("start", "start"),
            node("c", "tool", tool="calculator", arguments={"expression": "6*7"}, require_approval=True),
            node("e", "end", output="{{c.result}}"),
        ],
        [edge("start", "c"), edge("c", "e")],
    )


async def set_policy(env: Env, **policy: str) -> None:
    assert (await env.api("PUT", "/approval-policies", json={"policies": policy})).status_code == 200


async def test_workflow_tool_waits_for_a_person_by_default(env: Env) -> None:
    run_id = await start(env, await make(env, calculator_flow()))
    approval = (await pending(env, run_id))[0]
    assert approval["tool"] == "calculator" and approval["status"] == "pending"
    await env.api("POST", f"/approvals/{approval['id']}/approve", json={})
    assert (await env.wait_run(run_id))["status"] == "completed"


async def test_workflow_low_risk_tool_is_approved_by_policy_when_the_owner_allows_it(env: Env) -> None:
    await set_policy(env, tools_low_risk="auto")
    run_id = await start(env, await make(env, calculator_flow()))
    done = await env.wait_run(run_id)  # nobody approves anything
    assert done["status"] == "completed", done
    rows = (await env.api("GET", "/approvals?status=approved")).json()["approvals"]
    mine = [a for a in rows if a["run_id"] == run_id]
    assert len(mine) == 1 and mine[0]["tool"] == "calculator" and "policy" in mine[0]["reason"]
    assert not (await env.api("GET", "/approvals")).json()["approvals"]
    kinds = [e["event_type"] for e in await env.events(run_id)]
    assert kinds.index("approval.requested") < kinds.index("approval.approved") < kinds.index("tool.execution.started")
    assert kinds.count("approval.requested") == 1  # once, even though the node is entered again after the decision


async def test_workflow_tool_is_blocked_by_a_disabled_policy(env: Env) -> None:
    await set_policy(env, tools_low_risk="disabled")
    run_id = await start(env, await make(env, calculator_flow()))
    done = await env.wait_run(run_id)
    assert done["status"] == "failed" and done["error"]["code"] == "disabled_by_policy"
    assert not [e for e in await env.events(run_id) if e["event_type"] == "tool.execution.started"]


async def test_workflow_medium_risk_tool_never_runs_without_a_person_even_if_everything_else_is_auto(env: Env) -> None:
    await set_policy(env, tools_low_risk="auto", plan="auto", merge_main="auto")
    assert (
        await env.api("PUT", "/approval-policies", json={"policies": {"tools_high_risk": "auto"}})
    ).status_code == 422
    d = graph(
        [
            node("start", "start"),
            node("h", "http_request", url="http://example.invalid/x", allowed_hosts=["other.host"]),
            node("e", "end"),
        ],
        [edge("start", "h"), edge("h", "e")],
    )
    run_id = await start(env, await make(env, d))
    approval = (await pending(env, run_id))[0]  # still waits for the owner
    assert approval["tool"] == "http_get" and approval["status"] == "pending"
    await env.api("POST", f"/approvals/{approval['id']}/reject", json={"reason": "no"})
    await env.wait_run(run_id)


async def test_an_explicit_approval_node_is_always_a_person_whatever_the_policies_say(env: Env) -> None:
    await set_policy(env, tools_low_risk="auto", plan="auto", merge_main="auto")
    run_id = await start(env, await make(env, template("approval_gate")), "2+3")
    approval = (await pending(env, run_id))[0]  # the author asked a person on purpose
    assert approval["tool"] == "workflow_approval" and approval["status"] == "pending"
    await env.wait_run(run_id, "waiting_approval")
    await env.api("POST", f"/approvals/{approval['id']}/approve", json={})
    assert (await env.wait_run(run_id))["status"] == "completed"
