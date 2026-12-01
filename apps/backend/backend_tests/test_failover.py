from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from app.connections.base import (
    ChatMessage,
    ConnectionCapabilities,
    ConnectionFailure,
    ConnectionHealth,
    GenerationChunk,
    GenerationRequest,
    GenerationResult,
)
from app.connections.failover import FailoverConnection, may_fail_over


def caps(native: str = "unsupported") -> ConnectionCapabilities:
    return ConnectionCapabilities(
        streaming="supported",
        native_tool_calling=native,  # type: ignore[arg-type]
        structured_output="not_verified",
        multimodal_input="not_verified",
        usage_reporting="unsupported",
        agent_mode="unsupported",
        max_concurrency=1,
        max_prompt_chars=1000,
    )


class Fake:
    kind = "api"

    def __init__(
        self,
        id: str,
        *,
        text: str = "",
        fail: ConnectionFailure | None = None,
        native: str = "unsupported",
        say_first: str = "",
    ) -> None:
        self.id, self.text, self.fail, self.native, self.say_first = id, text, fail, native, say_first
        self.calls = 0

    async def capabilities(self) -> ConnectionCapabilities:
        return caps(self.native)

    async def health(self) -> ConnectionHealth:
        return ConnectionHealth(state="ok")

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        raise NotImplementedError

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        self.calls += 1
        if self.say_first:
            yield GenerationChunk(text=self.say_first)
        if self.fail:
            raise self.fail
        yield GenerationChunk(text=self.text)
        yield GenerationChunk(result=GenerationResult(content=""))


def builder(conn: Fake):  # type: ignore[no-untyped-def]
    async def build() -> Fake:
        return conn

    return build


REQ = GenerationRequest(messages=[ChatMessage(role="user", content="hi")])


async def test_the_next_connection_answers_when_the_first_cannot() -> None:
    main = Fake("a", fail=ConnectionFailure("endpoint_unreachable", "x", retryable=True))
    backup = Fake("b", text="from b")
    conn = FailoverConnection(main, [("b", builder(backup))])
    out = await conn.generate(REQ)
    assert out.content == "from b" and conn.used == "b" and main.calls == 1


async def test_nothing_is_retried_when_the_prompt_may_have_been_delivered() -> None:
    main = Fake("a", fail=ConnectionFailure("stream_ended", "x", uncertain=True))
    backup = Fake("b", text="from b")
    with pytest.raises(ConnectionFailure):
        await FailoverConnection(main, [("b", builder(backup))]).generate(REQ)
    assert backup.calls == 0


async def test_a_page_that_needs_a_person_is_never_worked_around() -> None:
    main = Fake("a", fail=ConnectionFailure("USER_ACTION_REQUIRED", "sign in"))
    backup = Fake("b", text="from b")
    with pytest.raises(ConnectionFailure) as e:
        await FailoverConnection(main, [("b", builder(backup))]).generate(REQ)
    assert e.value.code == "USER_ACTION_REQUIRED" and backup.calls == 0


async def test_no_switch_once_text_has_streamed() -> None:
    main = Fake("a", say_first="partial", fail=ConnectionFailure("timeout", "x", retryable=True))
    backup = Fake("b", text="from b")
    with pytest.raises(ConnectionFailure):
        await FailoverConnection(main, [("b", builder(backup))]).generate(REQ)
    assert backup.calls == 0


async def test_a_backup_with_different_tool_support_is_skipped() -> None:
    main = Fake("a", native="supported", fail=ConnectionFailure("rate_limited", "x", retryable=True))
    odd = Fake("b", text="from b", native="unsupported")
    same = Fake("c", text="from c", native="supported")
    conn = FailoverConnection(main, [("b", builder(odd)), ("c", builder(same))])
    assert (await conn.generate(REQ)).content == "from c" and odd.calls == 0


async def test_the_last_failure_is_raised_when_every_connection_fails() -> None:
    fail = ConnectionFailure("endpoint_unreachable", "x", retryable=True)
    conn = FailoverConnection(Fake("a", fail=fail), [("b", builder(Fake("b", fail=fail)))])
    with pytest.raises(ConnectionFailure):
        await conn.generate(REQ)


def test_which_failures_may_fail_over() -> None:
    assert may_fail_over(ConnectionFailure("timeout", "x", retryable=True))
    assert may_fail_over(ConnectionFailure("key_rejected", "x"))
    assert not may_fail_over(ConnectionFailure("endpoint_error", "x"))  # a 4xx the other side refused
    assert not may_fail_over(ConnectionFailure("SESSION_EXPIRED", "x", retryable=True))
