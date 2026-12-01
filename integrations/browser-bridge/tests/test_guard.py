from __future__ import annotations

from fastapi.testclient import TestClient
from nexus_bridge import guard as g
from nexus_bridge.guard import GuardState, Snapshot, decide


def snap(now: float, **kw: object) -> Snapshot:
    base: dict[str, object] = {"running": True, "page_open": True, "connected": True}
    base.update(kw)
    return Snapshot(now=now, **base)  # type: ignore[arg-type]


def kinds(actions: list[tuple[str, str]]) -> list[str]:
    return [a[0] for a in actions]


def test_a_healthy_window_needs_nothing() -> None:
    st = GuardState()
    assert decide(snap(0), st) == []
    assert decide(snap(500, agent_state="ready", hidden=False), st) == []


def test_a_closed_browser_is_opened_after_a_short_grace_then_not_in_a_loop() -> None:
    st = GuardState()
    assert decide(snap(0, running=False, page_open=False, connected=False), st) == []
    assert decide(snap(g.CLOSED_GRACE_S, running=False, page_open=False, connected=False), st) == [
        ("launch", "browser_closed")
    ]
    # 10 minutes must pass before the next repair
    assert decide(snap(g.CLOSED_GRACE_S + 60, running=False, page_open=False, connected=False), st) == []
    later = g.CLOSED_GRACE_S + g.REPAIR_COOLDOWN_S
    assert kinds(decide(snap(later, running=False, page_open=False, connected=False), st)) == ["launch"]


def test_a_page_that_stays_disconnected_is_reloaded_three_times_then_the_owner_is_told_once() -> None:
    st = GuardState()
    t = 0.0
    decide(snap(t, connected=False), st)
    t += g.DISCONNECT_GRACE_S
    assert decide(snap(t, connected=False), st) == [("reload", "not_connected")]
    for _ in range(2):
        t += g.REPAIR_COOLDOWN_S
        assert kinds(decide(snap(t, connected=False), st)) == ["reload"]
    t += g.REPAIR_COOLDOWN_S
    assert decide(snap(t, connected=False), st) == [("alert", "repairs_exhausted")]
    assert decide(snap(t + 30, connected=False), st) == []  # the same alert is not repeated


def test_connecting_resets_the_tries() -> None:
    st = GuardState(tries=2)
    decide(snap(0, connected=True), st)
    assert st.tries == 0


def test_a_connected_page_without_a_composer_is_reloaded_after_two_minutes() -> None:
    st = GuardState()
    assert decide(snap(0, agent_state="offline"), st) == []
    assert decide(snap(g.BLANK_GRACE_S, agent_state="offline"), st) == [("reload", "no_composer")]
    st2 = GuardState()
    decide(snap(0, agent_state="offline"), st2)
    decide(snap(60, agent_state="ready"), st2)  # it came back: the clock starts over
    assert decide(snap(g.BLANK_GRACE_S + 1, agent_state="offline"), st2) == []


def test_a_hidden_page_is_brought_to_the_front_not_more_often_than_every_five_minutes() -> None:
    st = GuardState()
    assert decide(snap(0, hidden=True), st) == []
    assert decide(snap(g.HIDDEN_GRACE_S, hidden=True), st) == [("activate", "page_hidden")]
    assert decide(snap(g.HIDDEN_GRACE_S + 60, hidden=True), st) == []
    assert kinds(decide(snap(g.HIDDEN_GRACE_S + g.HIDDEN_COOLDOWN_S, hidden=True), st)) == ["activate"]


def test_a_human_check_is_never_touched_and_the_tab_resumes_only_after_the_page_clears() -> None:
    waiting = "WAITING_FOR_USER"
    st = GuardState()
    assert decide(snap(0, tab_state=waiting, page_ok_for=None), st) == [("alert", "needs_human")]
    assert decide(snap(30, tab_state=waiting, page_ok_for=None), st) == []  # one alert, no repair
    assert decide(snap(60, tab_state=waiting, page_ok_for=3.0), st) == []  # not clear long enough
    assert decide(snap(100, tab_state=waiting, page_ok_for=g.RESUME_AFTER_OK_S), st) == [("resume", "check_cleared")]


def test_resuming_stops_after_three_times_in_half_an_hour() -> None:
    st = GuardState()
    waiting = "WAITING_FOR_USER"
    for i in range(3):
        assert decide(snap(i * 10, tab_state=waiting, page_ok_for=30.0), st) == [("resume", "check_cleared")]
    assert decide(snap(40, tab_state=waiting, page_ok_for=30.0), st) == [("alert", "resume_loop")]
    later = g.RESUME_WINDOW_S + 100
    assert decide(snap(later, tab_state=waiting, page_ok_for=30.0), st) == [("resume", "check_cleared")]


def test_guard_settings_are_saved_validated_and_survive_a_restart(client: TestClient) -> None:
    ok = client.put("/v1/browser/profiles/default/guard", json={"enabled": True, "url": "https://arena.ai"})
    assert ok.json() == {"enabled": True, "url": "https://arena.ai"}
    bad = client.put("/v1/browser/profiles/default/guard", json={"enabled": True, "url": "file:///etc/passwd"})
    assert bad.status_code == 422
    assert client.put("/v1/browser/profiles/nope/guard", json={"enabled": False}).status_code == 404
    default = client.get("/v1/browser/profiles").json()["profiles"][0]
    assert default["guard"]["enabled"] is True and default["guard"]["url"] == "https://arena.ai"
