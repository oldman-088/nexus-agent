"""Every mission prompt goes into an empty chat. The bridge is a fake HTTP transport that plays a chat page: what
was typed into which conversation is recorded, so context bleeding between tasks would show."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from app.connections import browser
from app.connections.base import ChatMessage, ConnectionFailure, GenerationRequest
from app.connections.bridge_client import BridgeClient
from app.connections.browser import BrowserSessionConnection
from app.connections.gate import ConnectionGate, GatedConnection
from app.core.config import Settings


class Page:
    def __init__(self, *, button_works: bool = True, state: str = "READY") -> None:
        self.chats: list[list[str]] = [[]]
        self.button_works = button_works
        self.state = state
        self.commands: list[str] = []
        self.known: set[str] = set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/v1/adapters/"):
            return httpx.Response(200, json={"capabilities": {}})
        if path == "/v1/operations":
            key = request.url.params["key"]
            found = key in self.known
            return httpx.Response(200, json={"found": found, "epoch": "e", "status": "completed", "content": "old"})
        if path.endswith("/commands"):
            name = json.loads(request.content)["name"]
            self.commands.append(name)
            chat = self.chats[-1]
            data: dict[str, Any] = {}
            if name == "new_session" and self.button_works:
                self.chats.append([])
            if name == "read_last_reply":
                data = {"found": bool(chat), "question": chat[-1] if chat else ""}
            return httpx.Response(200, json={"response": {"status": "completed", "data": data}})
        if path.startswith("/v1/tabs/"):
            return httpx.Response(200, json={"connected": True, "state": self.state})
        if path == "/v1/requests":
            body = json.loads(request.content)
            self.chats[-1].append(body["text"])
            self.known.add(body["idempotency_key"])
            return httpx.Response(202, json={"request": {"request_id": "r"}})
        if path.endswith("/stream"):
            final = {"status": "completed", "content": "ok"}
            return httpx.Response(200, text=f"event: final\ndata: {json.dumps(final)}\n\n")
        return httpx.Response(404, json={})


def connect(page: Page, profile: str | None = None, id: str = "c") -> BrowserSessionConnection:
    client = httpx.AsyncClient(transport=httpx.MockTransport(page), base_url="http://127.0.0.1:8765")
    bridge = BridgeClient(Settings(bridge_token="t"), client=client)
    return BrowserSessionConnection(id, bridge, "tab", "arena", profile_id=profile)


def ask(text: str, key: str, fresh: bool = True) -> GenerationRequest:
    return GenerationRequest(
        messages=[ChatMessage(role="user", content=text)], idempotency_key=key, new_conversation=fresh
    )


@pytest.fixture(autouse=True)
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(browser, "_POLL_S", 0.01)
    monkeypatch.setattr(browser, "NEW_CHAT_WAIT_S", 0.05)


async def test_each_task_is_typed_into_its_own_chat() -> None:
    page = Page()
    conn = connect(page)
    await conn.generate(ask("task one", "k1"))
    await conn.generate(ask("task two", "k2"))
    assert [len(c) for c in page.chats] == [1, 1]
    assert "task two" in page.chats[1][0] and "task one" not in page.chats[1][0]
    assert page.commands.count("new_session") == 1  # the first chat was already empty


async def test_nothing_is_sent_when_the_new_chat_does_not_appear() -> None:
    page = Page(button_works=False)
    conn = connect(page)
    await conn.generate(ask("task one", "k1"))
    with pytest.raises(ConnectionFailure) as failed:
        await conn.generate(ask("task two", "k2"))
    assert failed.value.code == "new_chat_failed" and not failed.value.uncertain
    assert len(page.chats) == 1 and len(page.chats[0]) == 1


async def test_a_key_the_bridge_already_has_leaves_the_page_alone() -> None:
    page = Page()
    conn = connect(page)
    await conn.generate(ask("task one", "k1"))
    page.commands.clear()
    await conn.generate(ask("task one", "k1"))
    assert page.commands == []


async def test_a_captcha_stops_before_anything_is_clicked_or_typed() -> None:
    page = Page(state="WAITING_FOR_USER")
    seen: list[str] = []

    async def hint(state: str, _value: Any) -> None:
        seen.append(state)

    conn = connect(page)
    conn.on_state = hint
    request = ask("task", "k1")
    request.timeout_s = 0.03
    with pytest.raises(ConnectionFailure) as failed:
        await conn.generate(request)
    assert failed.value.code == "USER_ACTION_REQUIRED"
    assert seen == ["waiting_for_user"] and page.commands == [] and page.chats == [[]]


async def test_a_chat_that_is_not_a_mission_keeps_its_conversation() -> None:
    page = Page()
    conn = connect(page)
    await conn.generate(ask("hello", "k1", fresh=False))
    await conn.generate(ask("and then?", "k2", fresh=False))
    assert len(page.chats) == 1 and len(page.chats[0]) == 2 and page.commands == []


async def test_two_connections_on_one_profile_never_type_at_the_same_time() -> None:
    page = Page()
    gate = ConnectionGate()
    a, b = (GatedConnection(connect(page, profile="p1", id=name), gate) for name in ("a", "b"))
    assert a.key == b.key == "profile:p1"
    await asyncio.gather(a.generate(ask("task one", "k1")), b.generate(ask("task two", "k2")))
    assert [len(c) for c in page.chats] == [1, 1]
    assert gate.max_seen["profile:p1"] == 1


async def test_a_mission_prompt_tells_the_page_to_answer_in_text() -> None:
    # Seen live: in agent mode the page ran commands, found no files and put up a question box. The reply never came.
    page = Page()
    conn = connect(page)
    await conn.generate(ask("task one", "k1"))
    await conn.generate(ask("hello", "k2", fresh=False))
    assert page.chats[0][0].endswith(browser.TEXT_ONLY)
    assert "Do not run tools" in browser.TEXT_ONLY and browser.TEXT_ONLY not in page.chats[0][1]
