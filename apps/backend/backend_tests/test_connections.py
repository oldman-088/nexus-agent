from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.connections.base import AgentCommand, ChatMessage, ConnectionFailure, GenerationRequest, ToolSpec
from app.connections.bridge_client import BridgeClient
from app.connections.browser import BrowserSessionConnection
from app.connections.ollama import OllamaConnection
from app.connections.openai_compat import OpenAICompatibleConnection
from app.core.config import Settings
from app.db.models import BrowserDevice, BrowserSession, Credential
from app.main import create_app
from sqlalchemy import select

from .conftest import PASSWORD, Env, fresh_state


class FakeBridge:
    """Just enough of the Local Browser Bridge HTTP API."""

    def __init__(self) -> None:
        self.tab: dict[str, Any] = {
            "tab_id": "tab1",
            "device_id": "dev1",
            "adapter_id": "mock",
            "state": "READY",
            "connected": True,
            "queue": [],
            "agent_state": "ready",
            "page_url": "http://127.0.0.1:4500/chat",
            "waiting_reason": None,
        }
        self.adapters: dict[str, dict[str, Any]] = {
            "mock": {
                "id": "mock",
                "name": "NEXUS Mock Provider",
                "real_provider": False,
                "terms_confirmed_at": None,
                "capabilities": {
                    "streaming": "supported",
                    "native_tool_calling": "unsupported",
                    "structured_output": "unsupported",
                    "multimodal_input": "unsupported",
                    "usage_reporting": "unsupported",
                    "agent_mode": "supported",
                    "max_concurrency": 1,
                    "max_prompt_chars": 5000,
                },
            },
            "realsite": {
                "id": "realsite",
                "name": "Real Site",
                "real_provider": True,
                "terms_confirmed_at": None,
                "capabilities": {},
            },
        }
        self.sse: list[str] = []
        self.submitted: list[dict[str, Any]] = []
        self.cancelled: list[str] = []
        self.down = False
        self.command_result: dict[str, Any] = {
            "request": {},
            "response": {"status": "completed", "data": {"clicked": True}},
        }

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("down")
        path = request.url.path
        if path == "/health":  # open on the real bridge too
            return httpx.Response(200, json={"ok": True})
        assert request.headers.get("authorization") == "Bearer bridge-token"
        if path == "/v1/tabs":
            return httpx.Response(200, json={"tabs": [self.tab]})
        if path == f"/v1/tabs/{self.tab['tab_id']}":
            return httpx.Response(200, json=self.tab)
        if path.startswith("/v1/tabs/") and path.endswith("/commands"):
            return httpx.Response(200, json=self.command_result)
        if path.startswith("/v1/adapters/"):
            a = self.adapters.get(path.rsplit("/", 1)[1])
            return (
                httpx.Response(200, json=a)
                if a
                else httpx.Response(404, json={"detail": {"code": "adapter_not_found", "message": "x"}})
            )
        if path == "/v1/requests" and request.method == "POST":
            body = json.loads(request.content)
            self.submitted.append(body)
            return httpx.Response(200, json={"request": {"request_id": "req1", "status": "queued"}, "duplicate": False})
        if path == "/v1/requests/req1/stream":
            return httpx.Response(
                200, headers={"content-type": "text/event-stream"}, content="".join(self.sse).encode()
            )
        if path == "/v1/requests/req1/cancel":
            self.cancelled.append("req1")
            return httpx.Response(200, json={"request": {}})
        return httpx.Response(404, json={})


def sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def final(status: str = "completed", content: str = "", error: dict[str, str] | None = None) -> str:
    return sse("final", {"status": status, "content": content, "error": error, "duration_ms": 12})


def make_bridge(fb: FakeBridge) -> BridgeClient:
    settings = Settings(bridge_token="bridge-token")
    return BridgeClient(
        settings, httpx.AsyncClient(transport=httpx.MockTransport(fb.handler), base_url="http://127.0.0.1:4317")
    )


@pytest.fixture
def fb() -> FakeBridge:
    return FakeBridge()


@pytest.fixture
async def benv(tmp_path: Path, template_db: Path, fb: FakeBridge):  # type: ignore[no-untyped-def]
    app = create_app(fresh_state(tmp_path, template_db), bridge=make_bridge(fb), migrate=False)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client,
    ):
        tok = (await client.post("/api/v1/auth/setup", json={"email": "o@example.com", "password": PASSWORD})).json()[
            "access_token"
        ]
        yield Env(app, app.state.c, client, tok, {"Authorization": f"Bearer {tok}"}, tmp_path)


def req(text: str = "hi", **kw: Any) -> GenerationRequest:
    return GenerationRequest(messages=[ChatMessage(role="user", content=text)], **kw)


# ----------------------------------------------------------------------------- browser connection over the bridge
async def test_browser_connection_is_stored_and_reports_honest_capabilities(benv: Env, fb: FakeBridge) -> None:
    r = await benv.api(
        "POST", "/connections", json={"kind": "browser_session", "name": "Mock tab", "config": {"tab_id": "tab1"}}
    )
    assert r.status_code == 201, r.text
    conn = r.json()
    assert (
        conn["config"]["adapter_id"] == "mock"
        and conn["terms_confirmed_at"] is None
        and "ciphertext" not in json.dumps(conn)
        and conn["has_credential"] is False
    )
    async with benv.c.db.session() as s:
        assert (await s.execute(select(BrowserDevice))).scalars().one().bridge_device_id == "dev1"
        assert (await s.execute(select(BrowserSession))).scalars().one().bridge_tab_id == "tab1"

    status = (await benv.api("GET", f"/connections/{conn['id']}/status")).json()
    caps = status["capabilities"]
    assert status["health"]["state"] == "ok"
    assert caps["native_tool_calling"] == "unsupported" and caps["usage_reporting"] == "unsupported"  # never claimed
    assert caps["max_concurrency"] == 1 and caps["agent_mode"] == "supported" and caps["max_prompt_chars"] == 5000
    fb.tab["state"] = "WAITING_FOR_USER"
    assert (await benv.api("GET", f"/connections/{conn['id']}/status")).json()["health"]["state"] == "waiting_for_user"
    fb.tab["connected"] = False
    assert (await benv.api("GET", f"/connections/{conn['id']}/status")).json()["health"] == {
        "state": "unavailable",
        "detail": "tab_disconnected",
        "queue": None,
    }


async def test_real_provider_needs_the_terms_confirmation(benv: Env, fb: FakeBridge) -> None:
    fb.tab["adapter_id"] = "realsite"
    body = {"kind": "browser_session", "name": "Real", "config": {"tab_id": "tab1"}}
    r = await benv.api("POST", "/connections", json=body)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "terms_required"  # nothing confirmed on the bridge
    fb.adapters["realsite"]["terms_confirmed_at"] = 1_700_000_000.0
    r = await benv.api("POST", "/connections", json=body)
    assert r.status_code == 422  # confirmed on the bridge, but not acknowledged here
    ok = await benv.api("POST", "/connections", json={**body, "terms_confirmed": True})
    assert ok.status_code == 201 and ok.json()["terms_confirmed_at"] == 1_700_000_000.0


async def test_browser_connection_errors(benv: Env, fb: FakeBridge) -> None:
    r = await benv.api(
        "POST", "/connections", json={"kind": "browser_session", "name": "x", "config": {"tab_id": "nope"}}
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "tab_not_found"
    fb.down = True
    r = await benv.api(
        "POST", "/connections", json={"kind": "browser_session", "name": "x", "config": {"tab_id": "tab1"}}
    )
    assert r.status_code == 503 and r.json()["detail"]["code"] == "bridge_unavailable"
    assert (await benv.api("GET", "/connections/bridge/tabs")).json() == {"available": False, "tabs": []}
    fb.down = False
    assert (await benv.api("GET", "/connections/bridge/tabs")).json()["tabs"][0]["tab_id"] == "tab1"
    assert (await benv.c.bridge.healthy()) is True


async def test_stream_applies_offsets_and_returns_the_final_text(fb: FakeBridge) -> None:
    fb.sse = [
        sse("delta", {"offset": 0, "text": "Hello "}),
        sse("delta", {"offset": 0, "text": "Hello "}),
        sse("delta", {"offset": 6, "text": "world"}),
        sse("delta", {"offset": 99, "text": "GAP"}),
        final(content="Hello world"),
    ]
    conn = BrowserSessionConnection("c", make_bridge(fb), "tab1", "mock")
    chunks = [c async for c in conn.stream(req())]
    assert "".join(c.text for c in chunks) == "Hello world"  # duplicates and gaps are not applied twice
    result = chunks[-1].result
    assert result is not None and result.content == "Hello world" and result.usage is None and result.model == "mock"
    assert fb.submitted[0]["text"] == "User:\nhi" and fb.submitted[0]["idempotency_key"]


async def test_prompt_larger_than_the_adapter_allows_is_refused_before_sending(fb: FakeBridge) -> None:
    conn = BrowserSessionConnection("c", make_bridge(fb), "tab1", "mock")
    with pytest.raises(ConnectionFailure) as err:
        await conn.generate(req("x" * 6000))
    assert err.value.code == "prompt_too_large" and fb.submitted == []


@pytest.mark.parametrize(
    ("status", "code", "uncertain"),
    [
        ("failed", "SESSION_EXPIRED", False),
        ("failed", "RATE_LIMITED", False),
        ("failed", "USER_ACTION_REQUIRED", False),
        ("uncertain", "UNCERTAIN_SUBMISSION", True),
        ("failed", "SELECTOR_NOT_FOUND", False),
    ],
)
async def test_bridge_errors_become_connection_failures(
    fb: FakeBridge, status: str, code: str, uncertain: bool
) -> None:
    fb.sse = [final(status, error={"code": code, "message": "m"})]
    with pytest.raises(ConnectionFailure) as err:
        await BrowserSessionConnection("c", make_bridge(fb), "tab1", "mock").generate(req())
    assert err.value.code == code and err.value.uncertain is uncertain


async def test_consumer_cancellation_stops_the_page_request(fb: FakeBridge) -> None:
    class Slow(httpx.AsyncByteStream):
        async def __aiter__(self):  # type: ignore[no-untyped-def]
            yield sse("delta", {"offset": 0, "text": "partial"}).encode()
            await asyncio.sleep(30)

    base = fb.handler

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/stream"):
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Slow())
        return base(request)

    bridge = BridgeClient(
        Settings(bridge_token="bridge-token"),
        httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://127.0.0.1:4317"),
    )
    conn = BrowserSessionConnection("c", bridge, "tab1", "mock")
    seen: list[str] = []

    async def consume() -> None:
        async for chunk in conn.stream(req()):
            seen.append(chunk.text)

    task = asyncio.create_task(consume())
    for _ in range(100):
        if seen:
            break
        await asyncio.sleep(0.02)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert seen == ["partial"] and fb.cancelled == ["req1"]  # the bridge was told to stop the page


async def test_waiting_for_user_and_queue_hints(fb: FakeBridge, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.connections.browser._POLL_S", 0.05)
    hints: list[tuple[str, Any]] = []

    async def on_state(kind: str, value: Any) -> None:
        hints.append((kind, value))

    class Gradual(httpx.AsyncByteStream):
        async def __aiter__(self):  # type: ignore[no-untyped-def]
            await asyncio.sleep(0.12)
            fb.tab.update(state="WAITING_FOR_USER", waiting_reason="verification")
            await asyncio.sleep(0.25)
            fb.tab.update(state="READY", waiting_reason=None)
            await asyncio.sleep(0.25)
            yield final(content="ok").encode()

    base = fb.handler

    def handler(request: httpx.Request) -> httpx.Response:
        return (
            httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Gradual())
            if request.url.path.endswith("/stream")
            else base(request)
        )

    bridge = BridgeClient(
        Settings(bridge_token="bridge-token"),
        httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://127.0.0.1:4317"),
    )
    fb.tab["queue"] = ["req0", "req1"]  # our request is second in line
    await BrowserSessionConnection("c", bridge, "tab1", "mock", on_state).generate(req())
    kinds = [k for k, _ in hints]
    assert ("queued", 2) in hints and "waiting_for_user" in kinds and "resumed" in kinds
    assert kinds.index("waiting_for_user") < kinds.index("resumed")


async def test_agent_mode_commands_go_through_the_bridge(fb: FakeBridge) -> None:
    conn = BrowserSessionConnection("c", make_bridge(fb), "tab1", "mock")
    ok = await conn.command(AgentCommand(name="keep_working"))
    assert ok.ok and ok.data == {"clicked": True}
    fb.command_result = {
        "request": {},
        "response": {"status": "failed", "error": {"code": "SELECTOR_NOT_FOUND", "message": "gone"}},
    }
    bad = await conn.command(AgentCommand(name="create_pr"))
    assert not bad.ok and bad.error == {"code": "SELECTOR_NOT_FOUND", "message": "gone"}
    assert await conn.agent_state() == "ready"
    fb.tab["connected"] = False
    assert await conn.agent_state() == "offline"


async def test_the_token_endpoint_says_which_token_file_this_backend_reads(env: Env) -> None:
    """A backend with its own bridge folder (a trial, a test) must not send the owner to the default one."""
    got = (await env.api("GET", "/connections/bridge/token")).json()
    assert got["token_file"] == str(env.c.settings.bridge_state_dir / "api-token")


def test_bridge_client_refuses_non_loopback_addresses() -> None:
    with pytest.raises(ValueError, match="loopback"):
        BridgeClient(Settings(bridge_url="http://10.0.0.5:4317"))


# ----------------------------------------------------------------------------- Ollama
def ollama_client(
    lines: list[dict[str, Any]], tags: list[str] | None = None, status: int = 200
) -> tuple[httpx.AsyncClient, list[dict[str, Any]]]:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": n} for n in (tags or [])]})
        sent.append(json.loads(request.content))
        return httpx.Response(status, content="\n".join(json.dumps(x) for x in lines).encode())

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), sent


async def test_ollama_streams_reports_usage_and_declares_tool_support_honestly() -> None:
    client, sent = ollama_client(
        [
            {"message": {"content": "Hel"}},
            {"message": {"content": "lo"}},
            {"done": True, "prompt_eval_count": 11, "eval_count": 3},
        ]
    )
    conn = OllamaConnection("o", "llama3", client=client)
    out = await conn.generate(req(tools=[ToolSpec(name="t", description="d", input_schema={"type": "object"})]))
    assert out.content == "Hello" and out.usage == {"input_tokens": 11, "output_tokens": 3}
    assert "tools" not in sent[0]  # the owner has not verified that this model handles tools
    caps = await conn.capabilities()
    assert (
        caps.native_tool_calling == "not_verified"
        and caps.usage_reporting == "supported"
        and caps.agent_mode == "unsupported"
    )
    assert (
        await OllamaConnection("o", "m", native_tools=True, client=client).capabilities()
    ).native_tool_calling == "supported"


async def test_ollama_native_tools_and_tool_calls() -> None:
    client, sent = ollama_client(
        [
            {
                "message": {
                    "content": "",
                    "tool_calls": [{"function": {"name": "calculator", "arguments": {"expression": "1+1"}}}],
                }
            },
            {"done": True},
        ]
    )
    out = await OllamaConnection("o", "m", native_tools=True, client=client).generate(
        req(tools=[ToolSpec(name="calculator", description="d", input_schema={"type": "object"})])
    )
    assert sent[0]["tools"][0]["function"]["name"] == "calculator"
    assert (
        out.tool_calls[0].name == "calculator"
        and out.tool_calls[0].arguments == {"expression": "1+1"}
        and out.usage is None
    )


async def test_ollama_health_and_errors() -> None:
    client, _ = ollama_client([], tags=["llama3:latest"])
    assert (await OllamaConnection("o", "llama3", client=client).health()).state == "ok"
    assert (await OllamaConnection("o", "other", client=client).health()).detail == "model_not_pulled"
    assert await OllamaConnection("o", "x", client=client).list_models() == ["llama3:latest"]
    down = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("x"))))
    assert (await OllamaConnection("o", "m", client=down).health()).state == "unavailable"
    with pytest.raises(ConnectionFailure) as err:
        await OllamaConnection("o", "m", client=down).generate(req())
    assert err.value.code == "ollama_unreachable" and err.value.retryable


async def test_local_connection_api_validates_the_address(benv: Env) -> None:
    assert (
        await benv.api("POST", "/connections", json={"kind": "local", "name": "x", "config": {"model": ""}})
    ).status_code == 422
    assert (
        await benv.api(
            "POST", "/connections", json={"kind": "local", "name": "x", "config": {"model": "m", "base_url": "ftp://x"}}
        )
    ).status_code == 422
    ok = await benv.api("POST", "/connections", json={"kind": "local", "name": "x", "config": {"model": "m"}})
    assert ok.status_code == 201 and ok.json()["config"]["base_url"] == "http://127.0.0.1:11434"
    status = (await benv.api("GET", f"/connections/{ok.json()['id']}/status")).json()
    assert status["health"]["state"] == "unavailable"  # Ollama is not running here: reported, not hidden


# --- OpenAI-compatible (off by default, key encrypted)
def sse_lines(*chunks: dict[str, Any]) -> bytes:
    return ("".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n").encode()


async def test_openai_compatible_stream_tool_calls_and_usage() -> None:
    body = sse_lines(
        {"choices": [{"delta": {"content": "Hi "}}]},
        {"choices": [{"delta": {"content": "there"}}]},
        {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call_9",
                                "function": {"name": "calculator", "arguments": '{"expression"'},
                            }
                        ]
                    }
                }
            ]
        },
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": ': "2+2"}'}}]}}]},
        {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 7}},
    )
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=body)

    conn = OpenAICompatibleConnection(
        "a",
        "https://api.example.com/v1/",
        "gpt-x",
        "sk-secret-key-123456",
        native_tools=True,
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    out = await conn.generate(
        req(tools=[ToolSpec(name="calculator", description="d", input_schema={"type": "object"})])
    )
    assert out.content == "Hi there" and out.usage == {"input_tokens": 5, "output_tokens": 7}
    assert out.tool_calls[0].id == "call_9" and out.tool_calls[0].arguments == {"expression": "2+2"}
    assert (
        seen[0].url == "https://api.example.com/v1/chat/completions"
        and seen[0].headers["authorization"] == "Bearer sk-secret-key-123456"
    )
    sent = json.loads(seen[0].content)
    assert sent["stream"] is True and sent["tools"][0]["function"]["name"] == "calculator"
    assert (await conn.capabilities()).usage_reporting == "partial" and (
        await conn.capabilities()
    ).structured_output == "not_verified"


@pytest.mark.parametrize(
    ("status", "code", "retry"),
    [(401, "key_rejected", False), (429, "rate_limited", True), (503, "endpoint_error", True)],
)
async def test_openai_compatible_error_mapping(status: int, code: str, retry: bool) -> None:
    conn = OpenAICompatibleConnection(
        "a",
        "https://x/v1",
        "m",
        "k",
        client=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(status))),
    )
    with pytest.raises(ConnectionFailure) as err:
        await conn.generate(req())
    assert err.value.code == code and err.value.retryable is retry


async def test_api_connection_is_off_until_enabled_and_the_key_is_encrypted(benv: Env) -> None:
    body = {
        "kind": "api",
        "name": "Cloud",
        "api_key": "sk-very-secret-key-123456",
        "config": {"base_url": "https://api.example.com/v1", "model": "m"},
    }
    off = await benv.api("POST", "/connections", json=body)
    assert off.status_code == 409 and off.json()["detail"]["code"] == "api_disabled"
    assert (await benv.api("GET", "/connections")).json()["api_enabled"] is False

    assert (await benv.api("PUT", "/connections/settings/api", json={"enabled": True})).status_code == 200
    r = await benv.api("POST", "/connections", json=body)
    assert r.status_code == 201
    conn = r.json()
    assert conn["has_credential"] is True
    everything = json.dumps(
        [r.json(), (await benv.api("GET", "/connections")).json(), (await benv.api("GET", "/audit")).json()]
    )
    assert "sk-very-secret-key-123456" not in everything  # never returned, never audited

    async with benv.c.db.session() as s:
        cred = (await s.execute(select(Credential))).scalars().one()
    assert cred.ciphertext != body["api_key"] and "sk-very" not in cred.ciphertext
    assert benv.c.secrets.decrypt(cred.ciphertext) == body["api_key"]
    assert (benv.c.settings.state_dir / "secret.key").stat().st_mode & 0o777 == 0o600

    # Turning it off again stops the connection from being used.
    await benv.api("PUT", "/connections/settings/api", json={"enabled": False})
    assert (await benv.api("GET", f"/connections/{conn['id']}/status")).json()["health"]["state"] == "not_configured"
    missing = await benv.api(
        "POST", "/connections", json={"kind": "api", "name": "x", "config": {"base_url": "https://a/v1", "model": "m"}}
    )
    assert missing.status_code in (409, 422)


async def test_connection_cannot_be_deleted_while_an_agent_uses_it(benv: Env) -> None:
    conn = (
        await benv.api("POST", "/connections", json={"kind": "local", "name": "x", "config": {"model": "m"}})
    ).json()
    agent = await benv.make_agent(connection_id=conn["id"])
    blocked = await benv.api("DELETE", f"/connections/{conn['id']}")
    assert blocked.status_code == 409 and blocked.json()["detail"]["code"] == "in_use"
    await benv.api("PUT", f"/agents/{agent['id']}", json={"spec": {**agent["spec"], "connection_id": None}})
    assert (await benv.api("DELETE", f"/connections/{conn['id']}")).status_code == 204


async def test_disabled_connection_cannot_be_used_by_a_run(benv: Env) -> None:
    conn = (
        await benv.api("POST", "/connections", json={"kind": "local", "name": "x", "config": {"model": "m"}})
    ).json()
    agent = await benv.make_agent(connection_id=conn["id"])
    await benv.api("PATCH", f"/connections/{conn['id']}", json={"enabled": False})
    conv = (await benv.api("POST", "/conversations", json={"agent_id": agent["id"]})).json()
    r = await benv.api("POST", f"/conversations/{conv['id']}/messages", json={"text": "hi"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "connection_unavailable"
