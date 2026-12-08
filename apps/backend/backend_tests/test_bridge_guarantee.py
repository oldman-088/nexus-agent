"""The backend only relies on the bridge's key guarantee when the bridge says it holds keys durably (MOCK bridge and
MOCK provider: no real bridge or browser is contacted)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from app.connections.base import ConnectionFailure, GenerationChunk, GenerationRequest
from app.connections.bridge_client import BridgeClient
from app.connections.browser import BrowserSessionConnection
from app.core.config import Settings
from app.services import external_ops as ext
from app.workforce.context import _weakest, call_role

from .conftest import Env
from .test_op_resolution import Recorder, setup


def bridge_with(health: Any, status: int = 200) -> BridgeClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if health is None:
            raise httpx.ConnectError("down")
        return httpx.Response(status, json=health)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://127.0.0.1:4317")
    return BridgeClient(Settings(), client)


async def test_a_bridge_that_reports_durable_keys_is_trusted_with_its_epoch() -> None:
    ok = {"status": "ok", "idempotency": {"persistent": True, "epoch": "e1"}}
    conn = BrowserSessionConnection("c", bridge_with(ok), "tab", "mock")
    assert await conn.guarantee() == ("provider", "e1")


@pytest.mark.parametrize(
    "health",
    [
        None,  # unreachable
        {"status": "ok"},  # an older bridge that keeps keys in memory and does not say otherwise
        {"status": "ok", "idempotency": {"persistent": False, "epoch": "e1"}},
        {"status": "ok", "idempotency": {"persistent": True}},  # no epoch: cannot tell whether keys were lost
    ],
)
async def test_every_other_answer_means_no_guarantee_at_all(health: Any) -> None:
    conn = BrowserSessionConnection("c", bridge_with(health), "tab", "mock")
    assert await conn.guarantee() == ("none", None)
    assert conn.delivery == "unsafe"  # and the static default no longer claims otherwise


def test_a_path_is_only_as_safe_as_its_weakest_connection() -> None:
    assert _weakest([("stateless", None), ("none", None)]) == ("none", None)
    assert _weakest([("provider", "e1"), ("none", None)]) == ("none", None)
    assert _weakest([("provider", "e1"), ("stateless", None)]) == ("provider", "e1")
    assert _weakest([("stateless", None), ("stateless", None)]) == ("stateless", None)


class Promising(Recorder):
    """A provider whose guarantee the test sets."""

    def __init__(self, mode: str, epoch: str | None) -> None:
        super().__init__()
        self.mode, self.epoch = mode, epoch

    async def guarantee(self) -> tuple[str, str | None]:
        return self.mode, self.epoch

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        self.sends.append(request.idempotency_key)
        yield GenerationChunk(text="sent")


async def use(env: Env, conn: Promising) -> None:
    async def build(_s: Any, _row: Any) -> Promising:
        return conn

    env.c.workforce.d.build_connection = build


async def interrupted(env: Env, ctx: Any, purpose: str, epoch: str | None) -> None:
    """A first attempt that started and never recorded its end (the process died)."""
    await ext.begin(
        env.c.db,
        organization_id=ctx.organization_id,
        key=f"model:{ctx.mission_id}:{purpose}",
        kind="model_call",
        target="c",
        idempotency="provider",
        epoch=epoch,
        input_value="hi",  # the prompt the interrupted call was sending
    )


async def test_a_resend_after_an_interruption_needs_a_bridge_that_still_knows_its_keys(env: Env) -> None:
    _conn, ctx, mid = await setup(env)
    member = ctx.manager
    assert member is not None

    # 1. the bridge holds keys durably and is the same store: the same key is sent again
    await interrupted(env, ctx, "g:1", "e1")
    good = Promising("provider", "e1")
    await use(env, good)
    assert await call_role(env.c.workforce.d, ctx, member, "hi", purpose="g:1") == "sent"
    assert good.sends == [f"{ctx.mission_id}:g:1"]

    # 2. the bridge cannot say it is durable (or is down): not sent, the operation is unknown
    await interrupted(env, ctx, "g:2", "e1")
    weak = Promising("none", None)
    await use(env, weak)
    with pytest.raises(ConnectionFailure) as exc:
        await call_role(env.c.workforce.d, ctx, member, "hi", purpose="g:2")
    assert exc.value.code == "outcome_unknown" and exc.value.uncertain and weak.sends == []

    # 3. the bridge's store was replaced (new epoch): the key it was given before is gone, so not sent either
    await interrupted(env, ctx, "g:3", "e1")
    lost = Promising("provider", "e2")
    await use(env, lost)
    with pytest.raises(ConnectionFailure) as exc:
        await call_role(env.c.workforce.d, ctx, member, "hi", purpose="g:3")
    assert exc.value.code == "outcome_unknown" and lost.sends == []
    rows = (await env.api("GET", "/external-operations?status=unknown&limit=500")).json()["operations"]
    assert {r["key"].split(":", 2)[2] for r in rows} >= {"g:2", "g:3"}
    await env.api("POST", f"/missions/{mid}/cancel")


def _conn_failing_with(error: Exception) -> BrowserSessionConnection:
    from app.connections.base import ConnectionCapabilities

    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://127.0.0.1:4317")
    conn = BrowserSessionConnection("c", BridgeClient(Settings(bridge_token="t"), client), "tab", "mock")

    async def no_launch(launch: bool = True) -> None:
        return None

    async def caps() -> ConnectionCapabilities:
        from app.connections.demo import DemoConnection

        return await DemoConnection("x").capabilities()

    conn.ensure_tab = no_launch  # type: ignore[method-assign,assignment]
    conn.capabilities = caps  # type: ignore[method-assign,assignment]
    return conn


async def _send(conn: BrowserSessionConnection) -> ConnectionFailure:
    from app.connections.base import ChatMessage

    request = GenerationRequest(messages=[ChatMessage(role="user", content="hi")], idempotency_key="k")
    with pytest.raises(ConnectionFailure) as exc:
        async for _ in conn.stream(request):
            pass
    return exc.value


async def test_a_failure_to_connect_proves_nothing_was_sent_but_a_timeout_does_not() -> None:
    never = await _send(_conn_failing_with(httpx.ConnectError("refused")))
    assert never.code == "bridge_unavailable" and never.retryable and not never.uncertain
    for error in (httpx.ReadTimeout("slow"), httpx.RemoteProtocolError("dropped"), httpx.ReadError("reset")):
        maybe = await _send(_conn_failing_with(error))
        assert maybe.uncertain, type(error).__name__  # the bridge may already have queued the prompt
