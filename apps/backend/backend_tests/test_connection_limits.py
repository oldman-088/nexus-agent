"""The request Ollama is sent, and how many requests a connection is given at once.

OFFLINE: the real Ollama adapter talks to a fake HTTP transport that records the exact bytes it was sent. No Ollama is
contacted and nothing listens on a port."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from app.connections import gate as gate_mod
from app.connections.base import (
    ChatMessage,
    ConnectionCapabilities,
    ConnectionFailure,
    ConnectionHealth,
    GenerationChunk,
    GenerationRequest,
)
from app.connections.factory import ConnectionFactory
from app.connections.gate import ConnectionGate, GatedConnection, connection_slot, waiting_hook
from app.connections.ollama import OllamaConnection
from app.db.models import ProviderConnection

from .conftest import Env

OK = b'{"message":{"content":"hi"}}\n{"done":true,"prompt_eval_count":3,"eval_count":1}\n'


class Capture:
    """A fake Ollama: keeps the body of every request exactly as it was serialised on the wire."""

    def __init__(self, status: int = 200, body: bytes = OK) -> None:
        self.bodies: list[dict[str, Any]] = []
        self.raw: list[bytes] = []
        self.paths: list[str] = []
        self.status, self.body = status, body

    def client(self) -> httpx.AsyncClient:
        def handler(request: httpx.Request) -> httpx.Response:
            self.raw.append(request.content)
            self.bodies.append(json.loads(request.content))
            self.paths.append(request.url.path)
            return httpx.Response(self.status, content=self.body)

        return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def ask(text: str = "hello", **kw: Any) -> GenerationRequest:
    return GenerationRequest(messages=[ChatMessage(role="user", content=text)], **kw)


def ollama(cap: Capture, **kw: Any) -> OllamaConnection:
    return OllamaConnection("conn_t", "qwen3:4b", client=cap.client(), **kw)


# ---------------------------------------------------------------- the serialised request
async def test_the_context_window_is_always_asked_for_explicitly() -> None:
    cap = Capture()
    await ollama(cap).generate(ask())
    assert cap.paths == ["/api/chat"]
    assert cap.bodies[0]["options"] == {"num_ctx": 8192}  # NEXUS's default, never Ollama's own
    assert cap.bodies[0]["model"] == "qwen3:4b" and cap.bodies[0]["stream"] is True


async def test_a_configured_window_and_output_limit_reach_the_wire() -> None:
    cap = Capture()
    await ollama(cap, num_ctx=16_384).generate(ask(max_tokens=300))
    assert cap.bodies[0]["options"] == {"num_ctx": 16_384, "num_predict": 300}
    assert b'"num_ctx":16384' in cap.raw[0].replace(b" ", b"")


async def test_think_is_not_sent_unless_the_owner_chose_it() -> None:
    cap = Capture()
    await ollama(cap).generate(ask())
    assert "think" not in cap.bodies[0]
    await ollama(cap, think=False).generate(ask())
    assert cap.bodies[1]["think"] is False
    await ollama(cap, think=True).generate(ask())
    assert cap.bodies[2]["think"] is True


async def test_a_model_that_rejects_think_gets_a_clear_permanent_error() -> None:
    cap = Capture(400, b'{"error":"\\"qwen3:4b\\" does not support thinking"}')
    with pytest.raises(ConnectionFailure) as exc:
        await ollama(cap, think=False).generate(ask())
    assert exc.value.code == "think_unsupported" and not exc.value.retryable and not exc.value.uncertain
    assert len(cap.bodies) == 1  # not sent again


async def test_a_400_without_think_set_is_an_ordinary_error() -> None:
    cap = Capture(400, b'{"error":"bad request"}')
    with pytest.raises(ConnectionFailure) as exc:
        await ollama(cap).generate(ask())
    assert exc.value.code == "ollama_error"


async def test_the_prompt_limit_follows_the_window() -> None:
    small = await OllamaConnection("a", "m", num_ctx=4096).capabilities()
    large = await OllamaConnection("b", "m", num_ctx=32_768).capabilities()
    assert small.max_prompt_chars == int(4096 * 0.6) * 3
    assert large.max_prompt_chars == int(32_768 * 0.6) * 3
    assert small.max_concurrency == 1  # a local model serves one request at a time


# ---------------------------------------------------------------- settings
async def test_window_think_and_concurrency_are_checked_and_stored(env: Env) -> None:
    body = {
        "kind": "local",
        "name": "o",
        "config": {"model": "m", "num_ctx": 4096, "think": False, "max_concurrency": 2},
    }
    r = await env.api("POST", "/connections", json=body)
    assert r.status_code == 201, r.text
    cfg = r.json()["config"]
    assert (cfg["num_ctx"], cfg["think"], cfg["max_concurrency"]) == (4096, False, 2)
    cid = r.json()["id"]
    r = await env.api("PATCH", f"/connections/{cid}", json={"config": {"num_ctx": 16_384, "think": None}})
    assert r.status_code == 200, r.text
    cfg = r.json()["config"]
    assert cfg["num_ctx"] == 16_384 and "think" not in cfg and cfg["max_concurrency"] == 2


@pytest.mark.parametrize(
    "bad",
    [
        {"num_ctx": 10},
        {"num_ctx": 10**7},
        {"num_ctx": "big"},
        {"think": "no"},
        {"max_concurrency": 0},
        {"max_concurrency": 500},
    ],
)
async def test_a_bad_setting_is_refused_and_nothing_is_stored(env: Env, bad: dict[str, Any]) -> None:
    r = await env.api("POST", "/connections", json={"kind": "local", "name": "o", "config": {"model": "m", **bad}})
    assert r.status_code == 422, r.text
    listed = (await env.api("GET", "/connections")).json()
    assert not [c for c in listed["connections"] if c["name"] == "o"]


async def test_the_factory_builds_the_connection_with_its_settings() -> None:
    factory = ConnectionFactory(None, None)  # type: ignore[arg-type]
    row = ProviderConnection(
        id="conn_x",
        organization_id="o",
        kind="local",
        name="n",
        config={"model": "m", "num_ctx": 12_288, "think": False},
    )
    conn = await factory.build(None, row)  # type: ignore[arg-type]
    assert isinstance(conn, GatedConnection) and isinstance(conn.inner, OllamaConnection)
    assert conn.inner.num_ctx == 12_288 and conn.inner.think is False
    assert (await conn.capabilities()).max_concurrency == 1
    plain = await factory.build(
        None, ProviderConnection(id="c", organization_id="o", kind="local", name="n", config={"model": "m"})
    )  # type: ignore[arg-type]
    assert plain.inner.num_ctx == 8192 and plain.inner.think is None  # type: ignore[attr-defined]


# ---------------------------------------------------------------- one request at a time
class Slow:
    """A connection that measures its own use: how many requests are inside at once, and the time each took.

    Its timeout starts when the request reaches it, exactly like a provider's read timeout."""

    kind = "local"

    def __init__(self, cid: str = "conn_slow", work_s: float = 0.2, max_conc: int = 1) -> None:
        self.id = cid
        self.work_s = work_s
        self.max_conc = max_conc
        self.inside = 0
        self.most_inside = 0
        self.order: list[str] = []
        self.timed_out: list[str] = []

    async def capabilities(self) -> ConnectionCapabilities:
        return ConnectionCapabilities(
            streaming="supported",
            native_tool_calling="not_verified",
            structured_output="partial",
            multimodal_input="not_verified",
            usage_reporting="supported",
            agent_mode="unsupported",
            max_concurrency=self.max_conc,
            max_prompt_chars=1000,
        )

    async def health(self) -> ConnectionHealth:
        return ConnectionHealth(state="ok", detail="ready")

    async def generate(self, request: GenerationRequest) -> Any:
        raise NotImplementedError

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        name = request.messages[-1].content
        self.inside += 1
        self.most_inside = max(self.most_inside, self.inside)
        self.order.append(name)
        try:
            try:
                async with asyncio.timeout(request.timeout_s):  # the provider's own response time limit
                    await asyncio.sleep(self.work_s)
            except TimeoutError:
                self.timed_out.append(name)
                raise ConnectionFailure("timeout", "too slow", retryable=True, uncertain=True) from None
            yield GenerationChunk(text=name)
        finally:
            self.inside -= 1


async def drain(conn: Any, name: str, timeout_s: float = 5.0) -> str:
    return "".join([c.text async for c in conn.stream(ask(name, timeout_s=timeout_s)) if c.text])


async def test_a_connection_is_never_given_more_requests_than_its_limit() -> None:
    inner = Slow(max_conc=1)
    conn = GatedConnection(inner, ConnectionGate())
    await asyncio.gather(*(drain(conn, f"r{i}") for i in range(5)))
    assert inner.most_inside == 1


async def test_a_higher_limit_allows_that_many_at_once_and_no_more() -> None:
    inner = Slow(max_conc=3)
    conn = GatedConnection(inner, ConnectionGate())
    await asyncio.gather(*(drain(conn, f"r{i}") for i in range(7)))
    assert inner.most_inside == 3


async def test_the_owner_can_set_the_limit_for_a_connection() -> None:
    inner = Slow(max_conc=1)
    conn = GatedConnection(inner, ConnectionGate(), configured_limit=2)
    await asyncio.gather(*(drain(conn, f"r{i}") for i in range(4)))
    assert inner.most_inside == 2


async def test_the_limit_is_shared_by_every_user_of_the_same_connection() -> None:
    gate, inner = ConnectionGate(), Slow(max_conc=1)
    a, b = GatedConnection(inner, gate), GatedConnection(inner, gate)  # two builds of the same connection
    await asyncio.gather(drain(a, "a1"), drain(b, "b1"), drain(a, "a2"), drain(b, "b2"))
    assert inner.most_inside == 1 and gate.max_seen["conn_slow"] == 1


async def test_different_connections_do_not_wait_for_each_other() -> None:
    gate = ConnectionGate()
    one, two = Slow("conn_one"), Slow("conn_two")
    started = time.monotonic()
    await asyncio.gather(drain(GatedConnection(one, gate), "x"), drain(GatedConnection(two, gate), "y"))
    assert time.monotonic() - started < 0.35  # about one request's time, not two


async def test_requests_are_served_in_the_order_they_came() -> None:
    inner = Slow(work_s=0.05)
    conn = GatedConnection(inner, ConnectionGate())
    tasks = []
    for i in range(5):
        tasks.append(asyncio.create_task(drain(conn, f"r{i}")))
        await asyncio.sleep(0.005)
    await asyncio.gather(*tasks)
    assert inner.order == [f"r{i}" for i in range(5)]


async def test_time_in_the_queue_does_not_count_against_the_providers_timeout() -> None:
    # Each request needs 0.3 s and is allowed 0.5 s by the provider. The second one waits 0.3 s in the queue first:
    # counted from the moment it was submitted it would have taken 0.6 s and failed.
    inner = Slow(work_s=0.3)
    conn = GatedConnection(inner, ConnectionGate())
    results = await asyncio.gather(drain(conn, "first", 0.5), drain(conn, "second", 0.5))
    assert results == ["first", "second"] and inner.timed_out == []


async def test_a_request_that_really_is_too_slow_still_times_out() -> None:
    inner = Slow(work_s=0.3)
    conn = GatedConnection(inner, ConnectionGate())
    with pytest.raises(ConnectionFailure) as exc:
        await drain(conn, "slow", 0.1)
    assert exc.value.code == "timeout" and inner.timed_out == ["slow"]


async def test_a_caller_can_wait_for_its_turn_before_starting_its_own_timeout() -> None:
    inner = Slow(work_s=0.3)
    conn = GatedConnection(inner, ConnectionGate())
    blocker = asyncio.create_task(drain(conn, "blocker"))
    await asyncio.sleep(0.02)
    started = time.monotonic()
    async with connection_slot(conn), asyncio.timeout(0.5):  # 0.5 s starts only when the slot is ours
        got = await drain(conn, "mine")  # the slot is already held by this task: it does not queue again
    assert got == "mine" and time.monotonic() - started > 0.25
    await blocker
    assert inner.most_inside == 1


async def test_a_waiting_request_keeps_telling_its_caller_it_is_alive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gate_mod, "WAIT_TICK_S", 0.05)
    inner = Slow(work_s=0.4)
    conn = GatedConnection(inner, ConnectionGate())
    beats: list[float] = []
    waiting_hook.set(lambda: beats.append(time.monotonic()))
    await asyncio.gather(drain(conn, "first"), drain(conn, "second"))
    assert len(beats) >= 3


async def test_a_cancelled_waiter_gives_its_place_up_and_frees_nothing_it_never_held() -> None:
    gate, inner = ConnectionGate(), Slow(work_s=0.2)
    conn = GatedConnection(inner, gate)
    first = asyncio.create_task(drain(conn, "first"))
    await asyncio.sleep(0.02)
    waiter = asyncio.create_task(drain(conn, "waiter"))
    await asyncio.sleep(0.02)
    assert gate.waiting("conn_slow") == 1
    waiter.cancel()
    await asyncio.gather(waiter, return_exceptions=True)
    assert gate.waiting("conn_slow") == 0
    await first
    assert gate.active("conn_slow") == 0
    assert await drain(conn, "later") == "later" and inner.most_inside == 1


async def test_a_failed_request_frees_its_place() -> None:
    gate, inner = ConnectionGate(), Slow(work_s=0.3)
    conn = GatedConnection(inner, gate)
    with pytest.raises(ConnectionFailure):
        await drain(conn, "fails", 0.05)
    assert gate.active("conn_slow") == 0
    assert await drain(conn, "next") == "next"


async def test_everything_else_of_the_connection_is_still_reachable() -> None:
    class WithGuarantee(Slow):
        async def guarantee(self) -> tuple[str, str | None]:
            return "provider", "e1"

    conn = GatedConnection(WithGuarantee(), ConnectionGate())
    assert await conn.guarantee() == ("provider", "e1")  # type: ignore[attr-defined]
    assert conn.id == "conn_slow" and conn.kind == "local"
    assert not hasattr(conn, "lookup")
