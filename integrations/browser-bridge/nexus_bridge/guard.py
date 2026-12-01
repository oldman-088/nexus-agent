"""Profile guard: keeps a browser profile's provider page open, connected and visible (ported from AATM's watchdog).

Per profile with the guard switched on, every check does at most one small, safe repair:

* the browser is closed, or the page is not open  -> open the profile / the page again;
* the page is open but its userscript is not connected for 3 minutes -> reload the page;
* the page is connected but draws no composer for 2 minutes           -> reload the page;
* the page is hidden or minimised for 90 seconds                      -> bring it to the front;
* the page asked for a person and now reports that no check is shown  -> resume the tab (at most 3 times in 30 min).

It never types, sends, clicks or solves anything, and it never touches a CAPTCHA or a login page: a reload only
runs the userscript again. Each window gets at most 3 repairs, 10 minutes apart, then the owner is told once.
The decision is a pure function (``decide``) so it can be tested without a browser.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx

from .hub import Hub
from .profiles import BrowserPool, GuardConfig
from .protocol import TabState
from .ws_userscript import normalize_origin

logger = logging.getLogger("nexus.bridge.guard")

CLOSED_GRACE_S = 20.0  # a browser or page that is gone this long is opened again
DISCONNECT_GRACE_S = 180.0  # an open page whose userscript is not connected (E56)
BLANK_GRACE_S = 120.0  # connected, but no composer is drawn
HIDDEN_GRACE_S = 90.0  # a page may be hidden this long
HIDDEN_COOLDOWN_S = 300.0
REPAIR_COOLDOWN_S = 600.0
REPAIR_MAX_TRIES = 3
RESUME_AFTER_OK_S = 15.0  # the page itself must report "no human check" this long before the tab is resumed
RESUME_MAX = 3
RESUME_WINDOW_S = 1800.0
ALERT_DEDUP_S = 600.0
NEVER = float("-inf")


@dataclass
class Snapshot:
    """What one check saw. Times are seconds on the monotonic clock."""

    now: float
    running: bool  # the browser's debugging port answers
    page_open: bool  # a page of the guarded site is open
    connected: bool  # that page's userscript is connected to the bridge
    agent_state: str | None = None
    tab_state: str | None = None
    page_ok_for: float | None = None  # seconds the page has reported no human check
    hidden: bool | None = None


@dataclass
class GuardState:
    closed_since: float | None = None
    disconnected_since: float | None = None
    blank_since: float | None = None
    hidden_since: float | None = None
    tries: int = 0
    last_repair: float = NEVER
    last_hidden_fix: float = NEVER
    resumes: list[float] = field(default_factory=list)
    alerted: dict[str, float] = field(default_factory=dict)


Action = tuple[str, str]  # (kind, code): kind is launch | reload | activate | resume | alert


def _alert(st: GuardState, code: str, now: float, out: list[Action]) -> None:
    if now - st.alerted.get(code, NEVER) >= ALERT_DEDUP_S:
        st.alerted[code] = now
        out.append(("alert", code))


def _repair(st: GuardState, now: float, kind: str, code: str, out: list[Action]) -> None:
    """One repair, if the window still has tries left and the last repair was long enough ago."""
    if st.tries >= REPAIR_MAX_TRIES:
        _alert(st, "repairs_exhausted", now, out)
        return
    if now - st.last_repair < REPAIR_COOLDOWN_S:
        return
    st.tries += 1
    st.last_repair = now
    out.append((kind, code))


def decide(snap: Snapshot, st: GuardState) -> list[Action]:
    """The actions for this check. Updates ``st``; never talks to a browser."""
    now = snap.now
    out: list[Action] = []

    if not snap.running or not snap.page_open:
        st.disconnected_since = st.blank_since = st.hidden_since = None
        st.closed_since = st.closed_since if st.closed_since is not None else now
        if now - st.closed_since >= CLOSED_GRACE_S:
            _repair(st, now, "launch", "browser_closed" if not snap.running else "page_closed", out)
        return out
    st.closed_since = None

    if not snap.connected:
        st.blank_since = None
        st.disconnected_since = st.disconnected_since if st.disconnected_since is not None else now
        if now - st.disconnected_since >= DISCONNECT_GRACE_S:
            _repair(st, now, "reload", "not_connected", out)
        return out
    st.disconnected_since = None
    st.tries = 0  # it connected: the counter starts over

    if snap.tab_state == TabState.WAITING_FOR_USER.value:
        st.blank_since = None
        recent = [t for t in st.resumes if now - t < RESUME_WINDOW_S]
        st.resumes = recent
        if snap.page_ok_for is not None and snap.page_ok_for >= RESUME_AFTER_OK_S:
            if len(recent) < RESUME_MAX:
                st.resumes.append(now)
                out.append(("resume", "check_cleared"))
            else:
                _alert(st, "resume_loop", now, out)  # it keeps coming back: wait for the owner
        else:
            _alert(st, "needs_human", now, out)
        return out

    if snap.agent_state == "offline":
        st.blank_since = st.blank_since if st.blank_since is not None else now
        if now - st.blank_since >= BLANK_GRACE_S:
            _repair(st, now, "reload", "no_composer", out)
    else:
        st.blank_since = None

    if snap.hidden:
        st.hidden_since = st.hidden_since if st.hidden_since is not None else now
        if now - st.hidden_since >= HIDDEN_GRACE_S and now - st.last_hidden_fix >= HIDDEN_COOLDOWN_S:
            st.last_hidden_fix = now
            out.append(("activate", "page_hidden"))
    else:
        st.hidden_since = None
    return out


def _origin_of(url: str) -> str | None:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}" if p.scheme and p.netloc else None


class ProfileGuard:
    """Runs ``decide`` for every guarded profile on an interval and carries out the actions."""

    def __init__(self, hub: Hub, pool: BrowserPool, interval_s: float = 30.0) -> None:
        self.hub = hub
        self.pool = pool
        self.interval_s = interval_s
        self.states: dict[str, GuardState] = {}

    async def run(self) -> None:
        while True:
            await asyncio.sleep(self.interval_s)
            await self.check_all()

    async def check_all(self) -> None:
        for pid, cfg in list(self.pool.guards.items()):
            if cfg.enabled and cfg.url:
                try:
                    await self.check(pid, cfg)
                except Exception:  # one broken profile must not stop the others
                    logger.exception("guard check failed profile=%s", pid)

    async def _snapshot(
        self, pid: str, cfg: GuardConfig, now: float
    ) -> tuple[Snapshot, list[dict[str, Any]], str | None]:
        browser = self.pool._get(pid)
        origin = normalize_origin(cfg.url)
        running = False
        targets: list[dict[str, Any]] = []
        if browser.configured:
            try:
                targets = await browser.targets()
                running = True
            except (httpx.HTTPError, ValueError):
                running = False
        pages = [t for t in targets if _origin_of(str(t.get("url") or "")) == origin]
        snap = Snapshot(now=now, running=running, page_open=bool(pages), connected=False)
        tab_id: str | None = None
        for page in pages:
            key, visibility = await browser.inspect(page)
            if visibility is not None:
                snap.hidden = (snap.hidden or False) or visibility == "hidden"
            tab = next((t for t in self.hub.tabs.values() if key and t.tab_key == key and t.ws is not None), None)
            if tab is not None:
                snap.connected = True
                tab_id = tab.tab_id
                snap.agent_state = tab.agent_state.value if tab.agent_state else None
                snap.tab_state = tab.state.value
                snap.page_ok_for = None if tab.page_ok_since is None else now - tab.page_ok_since
        return snap, pages, tab_id

    async def check(self, pid: str, cfg: GuardConfig) -> list[Action]:
        now = time.monotonic()
        snap, pages, tab_id = await self._snapshot(pid, cfg, now)
        actions = decide(snap, self.states.setdefault(pid, GuardState()))
        info = self.pool.guard_info.setdefault(pid, {})
        browser = self.pool._get(pid)
        for kind, code in actions:
            try:
                if kind == "launch":
                    await browser.launch(cfg.url)
                elif kind == "reload" and pages:
                    await browser.reload(pages[0])
                elif kind == "activate" and pages:
                    await browser.activate(str(pages[0]["id"]))
                elif kind == "resume" and tab_id:
                    await self.hub.resume(tab_id)
            except Exception:
                logger.exception("guard action failed profile=%s action=%s", pid, kind)
                continue
            if kind == "alert":
                info["last_alert"] = code
            else:
                info["last_action"] = f"{kind}:{code}"
            info["at"] = time.time()
            logger.info("guard profile=%s %s %s", pid, kind, code)
        if snap.connected and snap.tab_state != TabState.WAITING_FOR_USER.value:
            info.pop("last_alert", None)  # the problem is gone
        return actions
