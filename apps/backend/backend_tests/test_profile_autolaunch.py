from __future__ import annotations

from typing import Any

import pytest
from app.connections import browser as browser_mod
from app.connections.base import ConnectionFailure
from app.connections.bridge_client import BridgeError
from app.connections.browser import BrowserSessionConnection


class StubBridge:
    """The calls ensure_tab makes. ``reopen_after``: polls before an opened profile shows its tab."""

    def __init__(self, *, reopen_after: int | None = 1) -> None:
        self.tabs: dict[str, dict[str, Any]] = {}
        self.profile_tabs: list[str] = []
        self.launched: list[tuple[str, str | None]] = []
        self.reopen_after = reopen_after
        self.polls = 0

    async def tab(self, tab_id: str) -> dict[str, Any]:
        if tab_id not in self.tabs:
            raise BridgeError(404, "tab_not_found", "")
        return self.tabs[tab_id]

    async def profiles(self) -> list[dict[str, Any]]:
        if self.launched:
            self.polls += 1
            if self.reopen_after is not None and self.polls > self.reopen_after:
                self.tabs["new"] = {"connected": True, "adapter_id": "arena"}
                self.profile_tabs = ["new"]
        return [{"id": "p-1", "tab_ids": list(self.profile_tabs)}, {"id": "default", "tab_ids": []}]

    async def launch_profile(self, profile_id: str, url: str | None) -> dict[str, Any]:
        self.launched.append((profile_id, url))
        return {"launched": True}

    async def adapter(self, adapter_id: str) -> dict[str, Any]:
        return {"id": adapter_id, "origins": ["https://arena.ai"]}


def conn(bridge: StubBridge, profile: str | None = "p-1") -> BrowserSessionConnection:
    return BrowserSessionConnection("c1", bridge, "old", "arena", None, profile)  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(browser_mod, "_POLL_S", 0.0)


async def test_a_live_tab_is_used_as_it_is() -> None:
    bridge = StubBridge()
    bridge.tabs["old"] = {"connected": True, "adapter_id": "arena"}
    c = conn(bridge)
    await c.ensure_tab(launch=True)
    assert c.tab_id == "old" and bridge.launched == []


async def test_a_closed_browser_is_opened_and_the_new_tab_is_used() -> None:
    bridge = StubBridge(reopen_after=2)
    c = conn(bridge)
    await c.ensure_tab(launch=True)
    assert bridge.launched == [("p-1", "https://arena.ai")]
    assert c.tab_id == "new"


async def test_a_tab_already_open_in_the_profile_is_found_without_launching() -> None:
    bridge = StubBridge()
    bridge.tabs["other"] = {"connected": True, "adapter_id": "arena"}
    bridge.profile_tabs = ["other"]
    c = conn(bridge)
    await c.ensure_tab(launch=True)
    assert c.tab_id == "other" and bridge.launched == []


async def test_an_unpaired_profile_pauses_the_run_for_the_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(browser_mod, "PROFILE_WAIT_S", 3.0)
    monkeypatch.setattr(browser_mod, "_POLL_S", 1.0)
    monkeypatch.setattr(browser_mod.asyncio, "sleep", _no_sleep)
    c = conn(StubBridge(reopen_after=None))
    with pytest.raises(ConnectionFailure) as e:
        await c.ensure_tab(launch=True)
    assert e.value.code == "USER_ACTION_REQUIRED"


async def test_health_never_opens_a_browser() -> None:
    bridge = StubBridge()
    c = conn(bridge)
    with pytest.raises(ConnectionFailure):
        await c.ensure_tab(launch=False)
    assert bridge.launched == []


async def test_without_a_profile_nothing_changes() -> None:
    bridge = StubBridge()
    c = conn(bridge, profile=None)
    await c.ensure_tab(launch=True)
    assert c.tab_id == "old" and bridge.launched == []


async def _no_sleep(_s: float) -> None:
    return None
