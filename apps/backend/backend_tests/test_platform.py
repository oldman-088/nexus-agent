"""Memory scopes, knowledge retrieval, MCP, schedules, notifications, metrics and agent middleware."""

from __future__ import annotations

import asyncio
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Iterator
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import uvicorn
from app.connections.base import ChatMessage, GenerationRequest, GenerationResult
from app.db.models import Memory, Organization
from app.knowledge.service import chunk
from app.memory import service as memory
from app.memory.embeddings import LexicalEmbedder, similarity
from app.schedules.timing import TimingError, check, next_after
from app.tools.platform import PlatformContext, PlatformError
from mcp.server.mcpserver import MCPServer

from .conftest import Env, add_user
from .fakes import ScriptedConnection

_INFO = ["docker", "info"]
HAS_DOCKER = shutil.which(_INFO[0]) is not None and subprocess.run(_INFO, capture_output=True).returncode == 0  # noqa: S603


async def org_id(env: Env) -> str:
    return (await env.api("GET", "/auth/me")).json()["organization"]["id"]  # type: ignore[no-any-return]


async def demo_agent(env: Env, **spec: Any) -> dict[str, Any]:
    r = await env.api("POST", "/connections", json={"kind": "custom", "name": "Demo", "config": {"engine": "demo"}})
    return await env.make_agent(connection_id=r.json()["id"], **spec)


# ---------------------------------------------------------------- embeddings and chunks
def test_lexical_embeddings_rank_shared_words_and_fold_arabic_forms() -> None:
    e = LexicalEmbedder()
    q = e.one("invoice payment deadline")
    assert similarity(q, e.one("The payment deadline for the invoice is Friday")) > similarity(q, e.one("cats sleep"))
    assert similarity(e.one("إلى المدرسة"), e.one("الى المدرسه")) > 0.99


def test_chunks_cover_the_text_with_overlap() -> None:
    text = " ".join(f"word{i}" for i in range(1000))
    pieces = chunk(text)
    assert len(pieces) > 3 and all(len(p) <= 900 for p in pieces)
    assert "word0 " in pieces[0] and pieces[-1].endswith("word999")


# ---------------------------------------------------------------- memory isolation
async def test_memory_scopes_are_isolated(env: Env) -> None:
    org = await org_id(env)
    a, b = await demo_agent(env, name="A"), await demo_agent(env, name="B")
    ctx_a = PlatformContext(env.c.db, org, a["id"], "conv_a", "user_a")
    ctx_b = PlatformContext(env.c.db, org, b["id"], "conv_b", "user_b")
    for scope in ("agent", "conversation", "user"):
        await ctx_a.save(scope, f"secret falcon {scope}")
    mine = {r["scope"] for r in (await ctx_a.recall("secret falcon"))["results"]}
    assert mine == {"agent", "conversation", "user"}
    assert (await ctx_b.recall("secret falcon"))["results"] == []
    other_org = PlatformContext(env.c.db, "org_other", a["id"], "conv_a", "user_a")
    assert (await other_org.recall("secret falcon"))["results"] == []
    with pytest.raises(PlatformError):
        await ctx_a.save("organization", "agents cannot write this")


async def test_personal_memory_is_private_even_inside_an_organization(env: Env) -> None:
    org = await org_id(env)
    mine = (await env.api("POST", "/memories", json={"scope": "user", "content": "my private note"})).json()
    await env.api("POST", "/memories", json={"scope": "organization", "content": "shared note"})
    admin = await add_user(env, email="a2@example.com", role="admin", org_id=org)
    seen = [m["content"] for m in (await env.api("GET", "/memories", headers=admin)).json()["memories"]]
    assert seen == ["shared note"]
    assert (await env.api("DELETE", f"/memories/{mine['id']}", headers=admin)).status_code == 404
    member = await add_user(env, email="m@example.com", role="member", org_id=org)
    r = await env.api("POST", "/memories", json={"scope": "organization", "content": "x"}, headers=member)
    assert r.status_code == 403
    outsider = await add_user(env, email="z@example.com", role="owner")
    assert (await env.api("GET", "/memories", headers=outsider)).json()["memories"] == []


async def test_memory_edit_search_and_retention(env: Env) -> None:
    row = (await env.api("POST", "/memories", json={"scope": "organization", "content": "old text"})).json()
    await env.api("PUT", f"/memories/{row['id']}", json={"content": "the office opens at nine"})
    found = await env.api("POST", "/memories/search", json={"scope": "organization", "query": "office opens"})
    assert found.json()["results"][0]["content"] == "the office opens at nine"
    r = await env.api("PUT", "/memory-settings", json={"retention_days": {"organization": 30}})
    assert r.status_code == 200, r.text
    async with env.c.db.session() as s:
        stored = await s.get(Memory, row["id"])
        assert stored is not None
        stored.created_at = time.time() - 40 * 86400
        await s.commit()
        assert await memory.sweep(s) == 1
        await s.commit()


# ---------------------------------------------------------------- knowledge
async def test_documents_are_retrieved_with_their_source_and_granted_per_agent(env: Env) -> None:
    base = (await env.api("POST", "/knowledge-bases", json={"name": "Handbook"})).json()
    text = "Vacation requests need two weeks notice.\n\nThe VPN password rotates every month."
    r = await env.api("POST", f"/knowledge-bases/{base['id']}/documents", json={"name": "rules.md", "text": text})
    assert r.status_code == 201, r.text
    hit = (await env.api("POST", f"/knowledge-bases/{base['id']}/search", json={"query": "vacation notice"})).json()
    assert hit["results"][0]["source"] == {"document_id": r.json()["id"], "document": "rules.md", "chunk": 1}
    org = await org_id(env)
    call = env.c.gateway.prepare(
        allowed=["knowledge_search"], tool_config={}, approval_tools=[], name="knowledge_search",
        arguments={"query": "vacation"},
    )  # fmt: skip
    none = await env.c.gateway.execute(call, platform=PlatformContext(env.c.db, org))
    assert none["configured"] is False
    call = env.c.gateway.prepare(
        allowed=["knowledge_search"], tool_config={"knowledge_search": {"knowledge_bases": [base["id"]]}},
        approval_tools=[], name="knowledge_search", arguments={"query": "vacation"},
    )  # fmt: skip
    granted = await env.c.gateway.execute(call, platform=PlatformContext(env.c.db, org))
    assert granted["results"][0]["source"]["document"] == "rules.md"
    elsewhere = await env.c.gateway.execute(call, platform=PlatformContext(env.c.db, "org_other"))
    assert elsewhere["results"] == []
    outsider = await add_user(env, email="z@example.com", role="owner")
    path = f"/knowledge-bases/{base['id']}/search"
    assert (await env.api("POST", path, json={"query": "x"}, headers=outsider)).status_code == 404
    bad = {
        "name": "x",
        "tools": ["knowledge_search"],
        "tool_config": {"knowledge_search": {"knowledge_bases": ["kb_no"]}},
    }
    assert (await env.api("POST", "/agents", json=bad)).status_code == 422


# ---------------------------------------------------------------- MCP
def make_server() -> MCPServer:
    server = MCPServer("test")

    @server.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers."""
        return a + b

    @server.resource("memo://greeting")
    def greeting() -> str:
        return "hello from a resource"

    @server.prompt()
    def ask(topic: str) -> str:
        return f"Tell me about {topic}"

    return server


@pytest.fixture
def mcp_url() -> Iterator[str]:
    """A real MCP server over HTTP on a free local port."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    config = uvicorn.Config(make_server().streamable_http_app(), host="127.0.0.1", port=port, log_level="error")
    web = uvicorn.Server(config)
    thread = threading.Thread(target=web.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not web.started and time.monotonic() < deadline:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/mcp"
    web.should_exit = True
    thread.join(10)


async def test_http_mcp_server_playground_registry_and_approval(env: Env, mcp_url: str) -> None:
    body = {"name": "Math", "slug": "math", "transport": "http", "url": mcp_url}
    r = await env.api("POST", "/mcp/servers", json=body)
    assert r.status_code == 201, r.text
    server = r.json()
    assert server["status"] == "ok", server
    assert server["tools"][0]["registry_name"] == "mcp__math__add"
    called = await env.api(
        "POST", f"/mcp/servers/{server['id']}/call", json={"name": "add", "arguments": {"a": 2, "b": 3}}
    )
    assert called.json() == {"is_error": False, "text": "5"}, called.text
    checked = (await env.api("POST", f"/mcp/servers/{server['id']}/check")).json()
    assert checked["resources"][0]["uri"] == "memo://greeting" and checked["prompts"][0]["name"] == "ask"
    res = await env.api("POST", f"/mcp/servers/{server['id']}/resource", json={"uri": "memo://greeting"})
    assert res.json()["text"] == "hello from a resource"
    prompt = await env.api(
        "POST", f"/mcp/servers/{server['id']}/prompt", json={"name": "ask", "arguments": {"topic": "x"}}
    )
    assert "Tell me about x" in prompt.json()["text"]
    names = [t["name"] for t in (await env.api("GET", "/tools")).json()["tools"]]
    assert "mcp__math__add" in names

    # an agent uses it, and an MCP tool always waits for approval
    env.use(ScriptedConnection(['ACTION: {"tool": "mcp__math__add", "input": {"a": 20, "b": 22}}', "FINAL: done"]))
    agent = await demo_agent(env, tools=["mcp__math__add"])
    _conv, run_id = await env.chat(agent["id"], "add")
    await env.wait_run(run_id, "waiting_approval")
    approval = (await env.api("GET", "/approvals")).json()["approvals"][0]
    await env.api("POST", f"/approvals/{approval['id']}/approve", json={})
    assert (await env.wait_run(run_id))["status"] == "completed"
    done = [e for e in await env.events(run_id) if e["event_type"] == "tool.execution.completed"]
    assert done[0]["payload"]["output"]["text"] == "42"

    outsider = await add_user(env, email="z@example.com", role="owner")
    assert "mcp__math__add" not in [
        t["name"] for t in (await env.api("GET", "/tools", headers=outsider)).json()["tools"]
    ]
    r = await env.api("POST", f"/mcp/servers/{server['id']}/call", json={"name": "add"}, headers=outsider)
    assert r.status_code == 404
    r = await env.api("POST", "/agents", json={"name": "x", "tools": ["mcp__math__add"]}, headers=outsider)
    assert r.status_code == 422
    member = await add_user(env, email="m@example.com", role="member", org_id=await org_id(env))
    assert (await env.api("POST", "/mcp/servers", json={**body, "slug": "two"}, headers=member)).status_code == 403


async def test_an_unreachable_server_is_reported_not_hidden(env: Env) -> None:
    body = {"name": "Down", "slug": "down", "transport": "http", "url": "http://127.0.0.1:1/mcp"}
    server = (await env.api("POST", "/mcp/servers", json=body)).json()
    assert server["status"] == "error" and server["tools"] == [] and server["detail"]


STDIO = """
from mcp.server.mcpserver import MCPServer
import socket
server = MCPServer("boxed")

@server.tool()
def probe() -> str:
    try:
        socket.create_connection(("1.1.1.1", 53), 2)
        return "network reachable"
    except OSError:
        return "no network"

server.run("stdio")
"""


@pytest.mark.skipif(not HAS_DOCKER, reason="Docker is not available: stdio MCP servers run in the sandbox")
async def test_stdio_mcp_server_runs_inside_the_sandbox(env: Env) -> None:
    body = {"name": "Boxed", "slug": "boxed", "transport": "stdio", "code": STDIO}
    server = (await env.api("POST", "/mcp/servers", json=body)).json()
    assert server["status"] == "ok", server
    r = await env.api("POST", f"/mcp/servers/{server['id']}/call", json={"name": "probe"})
    assert r.json()["text"] == "no network", r.text


# ---------------------------------------------------------------- schedules
def test_timing_rules() -> None:
    at = datetime(2026, 3, 27, 12, 0, tzinfo=ZoneInfo("Europe/Berlin")).timestamp()
    nine = next_after("cron", "0 9 * * *", 0, "Europe/Berlin", None, None, at)
    assert nine is not None and datetime.fromtimestamp(nine, ZoneInfo("Europe/Berlin")).hour == 9
    after_change = next_after("cron", "0 9 * * *", 0, "Europe/Berlin", None, None, nine + 86400)
    assert after_change is not None  # still 09:00 local across the clock change
    assert datetime.fromtimestamp(after_change, ZoneInfo("Europe/Berlin")).hour == 9
    assert next_after("interval", "", 60, "UTC", 1000.0, None, 1130.0) == 1180.0
    assert next_after("once", "", 0, "UTC", 1000.0, None, 1000.0) is None
    assert next_after("interval", "", 60, "UTC", None, 1000.0, 990.0) is None
    for args in (("cron", "bad", 0, None, "UTC"), ("interval", "", 5, None, "UTC"), ("once", "", 0, None, "UTC"),
                 ("interval", "", 60, None, "Mars/Base")):  # fmt: skip
        with pytest.raises(TimingError):
            check(*args)


async def workflow_id(env: Env, expression: str = "{{input}}") -> str:
    d = {
        "schema_version": 1,
        "nodes": [
            {"id": "start", "type": "start", "config": {}},
            {"id": "c", "type": "tool", "config": {"tool": "calculator", "arguments": {"expression": expression}}},
            {"id": "e", "type": "end", "config": {}},
        ],
        "edges": [{"id": "a", "source": "start", "target": "c"}, {"id": "b", "source": "c", "target": "e"}],
    }
    wf = (await env.api("POST", "/workflows", json={"name": "Sum", "definition": d})).json()["id"]
    await env.api("POST", f"/workflows/{wf}/publish", json={})
    return wf  # type: ignore[no-any-return]


async def attempts(env: Env, count: int) -> list[dict[str, Any]]:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        r = await env.api("GET", f"/schedule-calendar?start={time.time() - 3600}&end={time.time() + 3600}")
        done = [i for i in r.json()["items"] if i["status"] in ("completed", "failed")]
        if len(done) >= count:
            return done
        await asyncio.sleep(0.2)
    raise AssertionError(f"expected {count} finished attempts, calendar: {r.json()}")


async def test_a_schedule_runs_its_target_once_and_stops(env: Env) -> None:
    body = {"name": "Now", "kind": "once", "start_at": time.time() + 1, "target_type": "workflow",
            "target_id": await workflow_id(env), "input": "6*7"}  # fmt: skip
    created = await env.api("POST", "/schedules", json=body)
    assert created.status_code == 201, created.text
    done = await attempts(env, 1)
    assert done[0]["status"] == "completed"
    run = (await env.api("GET", f"/workflow-runs/{done[0]['run_id']}")).json()["run"]
    assert "42" in run["output"]
    row = (await env.api("GET", "/schedules")).json()["schedules"][0]
    assert row["enabled"] is False and row["run_count"] == 1 and row["next_run_at"] is None


async def test_failures_are_retried_then_notified(env: Env) -> None:
    body = {"name": "Broken", "kind": "once", "start_at": time.time() + 1, "target_type": "workflow",
            "target_id": await workflow_id(env), "input": "not a sum", "retry_max": 1, "retry_delay_s": 1}  # fmt: skip
    await env.api("POST", "/schedules", json=body)
    done = await attempts(env, 2)
    assert [d["status"] for d in done] == ["failed", "failed"]
    notes = (await env.api("GET", "/notifications")).json()["notifications"]
    assert [(n["kind"], n["params"]["attempts"]) for n in notes] == [("schedule_failed", 2)]
    assert (await env.api("POST", "/notifications/read")).status_code == 204
    assert (await env.api("GET", "/notifications")).json()["notifications"][0]["read"] is True


async def test_due_schedules_fire_once_after_downtime_and_respect_max_runs(env: Env) -> None:
    await env.c.scheduler.stop()
    body = {"name": "Every", "kind": "interval", "interval_s": 60, "max_runs": 2, "target_type": "workflow",
            "target_id": await workflow_id(env), "input": "1"}  # fmt: skip
    first = (await env.api("POST", "/schedules", json=body)).json()["next_run_at"]
    await env.c.scheduler.tick(first + 3600)  # an hour of missed occurrences
    row = (await env.api("GET", "/schedules")).json()["schedules"][0]
    assert row["run_count"] == 1 and row["next_run_at"] > first + 3600
    await env.c.scheduler.tick(row["next_run_at"] + 1)
    row = (await env.api("GET", "/schedules")).json()["schedules"][0]
    assert row["run_count"] == 2 and row["enabled"] is False


async def test_the_emergency_stop_blocks_scheduled_runs_and_says_why(env: Env) -> None:
    body = {"name": "Blocked", "kind": "once", "start_at": time.time() + 1, "target_type": "workflow",
            "target_id": await workflow_id(env), "input": "1"}  # fmt: skip
    await env.api("POST", "/schedules", json=body)
    await env.api("POST", "/system/emergency-stop", json={"engaged": True})
    done = await attempts(env, 1)
    assert done[0]["status"] == "failed" and done[0]["run_id"] is None


# ---------------------------------------------------------------- metrics and middleware
async def test_metrics_come_from_stored_data_and_unreported_usage_is_null(env: Env) -> None:
    empty = (await env.api("GET", "/metrics")).json()
    assert empty["runs"]["total"] == 0 and empty["runs"]["success_rate"] is None and empty["connections"] == []
    agent = await demo_agent(env, tools=["calculator"])
    env.use(ScriptedConnection(['ACTION: {"tool": "calculator", "input": {"expression": "1+1"}}', "FINAL: 2"]))
    _c, run_id = await env.chat(agent["id"], "sum")
    await env.wait_run(run_id)
    m = (await env.api("GET", "/metrics?days=1")).json()
    assert m["runs"]["total"] == 1 and m["runs"]["success_rate"] == 1.0
    assert m["tools"][0]["tool"] == "calculator" and m["tools"][0]["count"] == 1
    assert m["connections"][0]["latency_ms"]["count"] == 2 and sum(d["runs"] for d in m["runs"]["per_day"]) == 1
    outsider = await add_user(env, email="z@example.com", role="owner")
    assert (await env.api("GET", "/metrics", headers=outsider)).json()["runs"]["total"] == 0


async def test_guardrails_block_requests_and_answers(env: Env) -> None:
    agent = await demo_agent(env, middleware={"blocked_terms": ["forbidden word"]})
    model = ScriptedConnection(["FINAL: this has the Forbidden Word inside"])
    env.use(model)
    conv, run_id = await env.chat(agent["id"], "hello")
    done = await env.wait_run(run_id)
    assert done["status"] == "failed" and done["error"]["code"] == "GUARDRAIL_BLOCKED"
    stored = (await env.api("GET", f"/conversations/{conv}")).json()["messages"]
    assert [m["role"] for m in stored] == ["user"]
    _c, second = await env.chat(agent["id"], "please say forbidden word")
    assert (await env.wait_run(second))["error"]["code"] == "GUARDRAIL_BLOCKED"


async def test_long_histories_are_summarized(env: Env) -> None:
    agent = await demo_agent(env, middleware={"summarize_after_chars": 600})
    seen: list[list[ChatMessage]] = []

    class Recorder(ScriptedConnection):
        async def generate(self, request: GenerationRequest) -> GenerationResult:
            return GenerationResult(content="SUMMARY OF IT ALL")

    model = Recorder(["FINAL: " + "a" * 300] * 3 + ["FINAL: end"])
    original = model.stream

    def spy(request: GenerationRequest) -> Any:
        seen.append(list(request.messages))
        return original(request)

    model.stream = spy  # type: ignore[method-assign]
    env.use(model)
    conv = (await env.api("POST", "/conversations", json={"agent_id": agent["id"]})).json()["id"]
    for i in range(4):
        r = await env.api("POST", f"/conversations/{conv}/messages", json={"text": f"question {i} " + "q" * 200})
        await env.wait_run(r.json()["run"]["id"])
    assert any("SUMMARY OF IT ALL" in m.content for m in seen[-1])
    assert not any("question 0" in m.content for m in seen[-1])
    async with env.c.db.session() as s:
        assert await s.get(Organization, await org_id(env)) is not None
