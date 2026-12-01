from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import pytest
from app.connections.base import ChatMessage, ConnectionFailure, GenerationRequest
from app.connections.claude import FALLBACK_BETA, AnthropicConnection, split_messages

from .conftest import Env


class _Stream:
    def __init__(self, chunks: list[str], stop: str = "end_turn") -> None:
        self.chunks, self.stop = chunks, stop
        self.text_stream = self._text()

    async def _text(self) -> Any:
        for c in self.chunks:
            yield c

    async def __aenter__(self) -> _Stream:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def get_final_message(self) -> Any:
        return SimpleNamespace(
            stop_reason=self.stop, model="claude-opus-5-5", usage=SimpleNamespace(input_tokens=11, output_tokens=7)
        )


class FakeClient:
    """Records the arguments of the stream call; ``beta`` is the path with fallbacks."""

    def __init__(self, chunks: list[str], stop: str = "end_turn", error: Exception | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._chunks, self._stop, self._error = chunks, stop, error
        self.messages = SimpleNamespace(stream=lambda **kw: self._make("plain", kw))
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=lambda **kw: self._make("beta", kw)))
        self.models = SimpleNamespace(retrieve=self._retrieve)

    def _make(self, path: str, kw: dict[str, Any]) -> _Stream:
        self.calls.append((path, kw))
        if self._error:
            raise self._error
        return _Stream(self._chunks, self._stop)

    async def _retrieve(self, _model: str) -> None:
        if self._error:
            raise self._error


def req(*messages: ChatMessage, model: str | None = None) -> GenerationRequest:
    return GenerationRequest(messages=list(messages), model=model)


def _status_error(cls: type[anthropic.APIStatusError], status: int) -> anthropic.APIStatusError:
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("x", response=httpx.Response(status, request=request), body=None)


def test_system_messages_go_to_the_system_field_and_tool_results_become_user_turns() -> None:
    system, turns = split_messages(
        [
            ChatMessage(role="system", content="Be brief."),
            ChatMessage(role="user", content="Hi"),
            ChatMessage(role="assistant", content="Hello"),
            ChatMessage(role="tool", content="result: 4"),
        ]
    )
    assert system == "Be brief."
    assert [t["role"] for t in turns] == ["user", "assistant", "user"]


async def test_streams_text_reports_usage_and_uses_the_fallback_path_for_opus() -> None:
    fake = FakeClient(["Hel", "lo"])
    conn = AnthropicConnection("c1", "claude-opus-5-5", "k", client=fake)
    out = await conn.generate(req(ChatMessage(role="user", content="hi")))
    assert out.content == "Hello"
    assert out.usage == {"input_tokens": 11, "output_tokens": 7}
    path, kw = fake.calls[0]
    assert path == "beta" and kw["betas"] == [FALLBACK_BETA] and kw["fallbacks"] == "default"
    assert kw["model"] == "claude-opus-5-5" and "thinking" not in kw


async def test_other_models_use_the_plain_path() -> None:
    fake = FakeClient(["ok"])
    conn = AnthropicConnection("c1", "claude-haiku-5-5", "k", client=fake)
    await conn.generate(req(ChatMessage(role="user", content="hi")))
    assert fake.calls[0][0] == "plain" and "fallbacks" not in fake.calls[0][1]


async def test_a_refusal_is_a_failure_not_an_empty_answer() -> None:
    conn = AnthropicConnection("c1", "claude-opus-5-5", "k", client=FakeClient([""], stop="refusal"))
    with pytest.raises(ConnectionFailure) as e:
        await conn.generate(req(ChatMessage(role="user", content="hi")))
    assert e.value.code == "refused"


@pytest.mark.parametrize(
    ("cls", "status", "code", "retry"),
    [
        (anthropic.AuthenticationError, 401, "key_rejected", False),
        (anthropic.PermissionDeniedError, 403, "key_rejected", False),
        (anthropic.NotFoundError, 404, "model_not_found", False),
        (anthropic.RateLimitError, 429, "rate_limited", True),
        (anthropic.InternalServerError, 500, "endpoint_error", True),
    ],
)
async def test_sdk_errors_map_to_connection_failures(
    cls: type[anthropic.APIStatusError], status: int, code: str, retry: bool
) -> None:
    conn = AnthropicConnection("c1", "claude-opus-5-5", "k", client=FakeClient([], error=_status_error(cls, status)))
    with pytest.raises(ConnectionFailure) as e:
        await conn.generate(req(ChatMessage(role="user", content="hi")))
    assert (e.value.code, e.value.retryable) == (code, retry)


async def test_health_and_honest_capabilities() -> None:
    ok = AnthropicConnection("c1", "claude-opus-5-5", "k", client=FakeClient([]))
    assert (await ok.health()).state == "ok"
    bad = AnthropicConnection(
        "c1", "claude-opus-5-5", "k", client=FakeClient([], error=_status_error(anthropic.AuthenticationError, 401))
    )
    assert (await bad.health()).state == "not_configured"
    caps = await ok.capabilities()
    assert caps.native_tool_calling == "unsupported" and caps.streaming == "supported"


async def test_claude_connection_is_created_through_the_api_without_an_endpoint(env: Env) -> None:
    body = {
        "kind": "api",
        "name": "Claude",
        "api_key": "sk-ant-very-secret-123456",
        "config": {"provider": "anthropic", "model": "claude-opus-5-5"},
    }
    assert (await env.api("POST", "/connections", json=body)).json()["detail"]["code"] == "api_disabled"
    await env.api("PUT", "/connections/settings/api", json={"enabled": True})
    r = await env.api("POST", "/connections", json=body)
    assert r.status_code == 201
    assert "sk-ant-very-secret" not in r.text
    assert r.json()["config"].get("provider") == "anthropic"


async def test_api_connections_declare_a_concurrency_of_64() -> None:
    from app.connections.openai_compat import OpenAICompatibleConnection

    claude = AnthropicConnection("c1", "claude-opus-5-5", "k", client=FakeClient([]))
    assert (await claude.capabilities()).max_concurrency == 64
    api = OpenAICompatibleConnection("c2", "https://api.example.com/v1", "m", "k")
    assert (await api.capabilities()).max_concurrency == 64
