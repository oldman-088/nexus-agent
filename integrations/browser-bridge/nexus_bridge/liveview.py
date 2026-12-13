"""Live view of a provider tab through a *managed* browser profile (Chrome DevTools Protocol on 127.0.0.1).

The owner opens provider tabs in a Chrome profile that the bridge launched with remote debugging enabled
(TD-009). The bridge streams screencast frames to the app and relays the owner's own input back. It never
reads cookies, storage or page content through CDP: the only page read is the ``data-nexus-tab`` marker that
the userscript sets, to find which browser target belongs to which tab. All interaction is the human's.
"""

from __future__ import annotations

import asyncio
import contextlib
import html
import itertools
import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlparse

import httpx
from pydantic import BaseModel, ConfigDict, Field
from websockets.asyncio.client import ClientConnection, connect

logger = logging.getLogger("nexus.bridge.liveview")

KEY_CODES = {
    "Enter": 13,
    "Backspace": 8,
    "Tab": 9,
    "Escape": 27,
    "ArrowLeft": 37,
    "ArrowUp": 38,
    "ArrowRight": 39,
    "ArrowDown": 40,
    "Delete": 46,
    "Home": 36,
    "End": 35,
    "PageUp": 33,
    "PageDown": 34,
}


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MouseIn(_In):
    type: Literal["mouse"]
    action: Literal["move", "down", "up", "wheel"]
    x: float = Field(ge=0, le=20000)
    y: float = Field(ge=0, le=20000)
    button: Literal["left", "right", "middle", "none"] = "left"
    click_count: int = Field(default=1, ge=0, le=3)
    delta_x: float = Field(default=0, ge=-10000, le=10000)
    delta_y: float = Field(default=0, ge=-10000, le=10000)


class KeyIn(_In):
    type: Literal["key"]
    action: Literal["down", "up"]
    key: str = Field(max_length=32)
    code: str = Field(default="", max_length=32)
    text: str = Field(default="", max_length=4)


class TextIn(_In):
    type: Literal["text"]
    text: str = Field(max_length=2000)


class NavigateIn(_In):
    type: Literal["navigate"]
    url: str = Field(max_length=2000)


class HistoryIn(_In):
    type: Literal["history"]
    direction: Literal["back", "forward"]


class SimpleIn(_In):
    type: Literal["activate", "list_tabs"]


class SwitchIn(_In):
    type: Literal["switch"]
    target_id: str = Field(max_length=64)


LiveInput = MouseIn | KeyIn | TextIn | NavigateIn | HistoryIn | SimpleIn | SwitchIn


class LiveEnvelope(BaseModel):
    msg: LiveInput = Field(discriminator="type")


class CdpError(Exception):
    pass


class CdpSession:
    """A minimal CDP client for one page target."""

    def __init__(self, ws_url: str) -> None:
        self.ws_url = ws_url
        self._ws: ClientConnection | None = None
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self.events: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=200)
        self._reader: asyncio.Task[None] | None = None

    async def open(self) -> None:
        self._ws = await connect(self.ws_url, max_size=32 * 1024 * 1024, open_timeout=5)
        self._reader = asyncio.get_running_loop().create_task(self._read())

    async def _read(self) -> None:
        assert self._ws is not None
        try:
            async for raw in self._ws:
                msg = json.loads(raw)
                if "id" in msg:
                    future = self._pending.pop(int(msg["id"]), None)
                    if future is not None and not future.done():
                        if "error" in msg:
                            future.set_exception(CdpError(str(msg["error"].get("message", "cdp error"))[:200]))
                        else:
                            future.set_result(msg.get("result") or {})
                elif self.events.full():
                    with contextlib.suppress(asyncio.QueueEmpty):
                        self.events.get_nowait()  # drop the oldest frame rather than block
                    self.events.put_nowait(msg)
                else:
                    self.events.put_nowait(msg)
        except Exception as exc:
            logger.debug("cdp reader stopped: %s", type(exc).__name__)
        finally:
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(CdpError("connection closed"))
            self.events.put_nowait({"method": "_closed"})

    async def call(self, method: str, params: dict[str, Any] | None = None, wait_s: float = 10) -> dict[str, Any]:
        if self._ws is None:
            raise CdpError("not connected")
        msg_id = next(self._ids)
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[msg_id] = future
        await self._ws.send(json.dumps({"id": msg_id, "method": method, "params": params or {}}))
        return await asyncio.wait_for(future, timeout=wait_s)

    async def close(self) -> None:
        if self._ws is not None:
            with contextlib.suppress(Exception):
                await self._ws.close()
        if self._reader is not None:
            self._reader.cancel()


def write_chrome_profile_name(pdir: Path, name: str | None) -> None:
    """Write the profile's name into Chrome's own files, so the browser shows it (profile button, profile picker).

    Chrome reads it from ``Local State`` (profile.info_cache) and ``Default/Preferences``. Cosmetic: never blocks
    a launch.
    """
    if not name:
        return
    try:
        local_path = pdir / "Local State"
        local = json.loads(local_path.read_text(encoding="utf-8")) if local_path.exists() else {}
        entry = local.setdefault("profile", {}).setdefault("info_cache", {}).setdefault("Default", {})
        entry["name"] = name
        entry["is_using_default_name"] = False
        local_path.write_text(json.dumps(local), encoding="utf-8")
        prefs_dir = pdir / "Default"
        prefs_dir.mkdir(parents=True, exist_ok=True)
        prefs_path = prefs_dir / "Preferences"
        prefs = json.loads(prefs_path.read_text(encoding="utf-8")) if prefs_path.exists() else {}
        prefs.setdefault("profile", {})["name"] = name
        prefs_path.write_text(json.dumps(prefs), encoding="utf-8")
    except (OSError, ValueError) as exc:
        logging.getLogger(__name__).warning("Could not write the Chrome profile name for %s: %s", pdir, exc)


def label_script(name: str) -> str:
    """The page script that titles a window with its profile's name: one write, and only if the title differs.

    No observer: a site that puts its own title back would answer every write, the two would rewrite it without pause,
    and the flood of title changes freezes the whole browser. The bridge runs this every few seconds, which is enough.
    """
    return "(()=>{const n=" + json.dumps(name) + ";if(document.title!==n)document.title=n})()"


class ManagedBrowser:
    def __init__(
        self,
        cdp_url: str | None,
        chrome_path: str | None,
        cdp_port: int,
        profile_dir: Path,
        name: str | None = None,
        user_data_dir: Path | None = None,
    ) -> None:
        # With ``user_data_dir`` the profile lives inside that (the user's main Chrome) folder, as a sub-profile named
        # like ``profile_dir``; otherwise it gets its own isolated ``--user-data-dir``.
        self.user_data_dir = user_data_dir
        self.name = name
        self.cdp_url = cdp_url.rstrip("/") if cdp_url else None
        self.chrome_path = chrome_path
        self.cdp_port = cdp_port
        self.profile_dir = profile_dir
        self.process: subprocess.Popen[bytes] | None = None

    @property
    def configured(self) -> bool:
        return self.cdp_url is not None

    async def targets(self) -> list[dict[str, Any]]:
        if not self.cdp_url:
            return []
        async with httpx.AsyncClient(timeout=3) as client:
            resp = await client.get(f"{self.cdp_url}/json/list")
            resp.raise_for_status()
            data = resp.json()
        return [t for t in data if isinstance(t, dict) and t.get("type") == "page"]

    async def reachable(self) -> bool:
        try:
            await self.targets()
            return True
        except (httpx.HTTPError, ValueError):
            return False

    async def close(self) -> bool:
        """Close the whole browser through its debugging port (works even if a previous bridge started it)."""
        if not self.cdp_url:
            return self.stop()
        try:
            async with httpx.AsyncClient(timeout=3) as client:
                ws_url = (await client.get(f"{self.cdp_url}/json/version")).json().get("webSocketDebuggerUrl")
        except (httpx.HTTPError, ValueError):
            return self.stop()
        if not isinstance(ws_url, str):
            return self.stop()
        session = CdpSession(ws_url)
        try:
            await session.open()
            await session.call("Browser.close", {}, wait_s=3)
        except (CdpError, OSError, TimeoutError):
            pass  # Chrome often drops the socket while closing
        finally:
            await session.close()
        return True

    async def activate(self, target_id: str) -> None:
        if not self.cdp_url:
            return
        async with httpx.AsyncClient(timeout=3) as client:
            await client.get(f"{self.cdp_url}/json/activate/{target_id}")

    async def tab_marker(self, target: dict[str, Any]) -> str | None:
        """The ``data-nexus-tab`` marker the userscript sets on a page (the only thing read through CDP)."""
        session = CdpSession(str(target["webSocketDebuggerUrl"]))
        try:
            await session.open()
            result = await session.call(
                "Runtime.evaluate",
                {"expression": "document.documentElement.dataset.nexusTab || ''", "returnByValue": True},
                wait_s=3,
            )
            value = result.get("result", {}).get("value")
            return value if isinstance(value, str) and value else None
        except (CdpError, OSError, TimeoutError, KeyError):
            return None
        finally:
            await session.close()

    async def inspect(self, target: dict[str, Any]) -> tuple[str | None, str | None]:
        """The userscript's tab marker and whether the page is visible. Nothing else of the page is read."""
        session = CdpSession(str(target["webSocketDebuggerUrl"]))
        try:
            await session.open()
            result = await session.call(
                "Runtime.evaluate",
                {
                    "expression": (
                        "JSON.stringify([document.documentElement.dataset.nexusTab||'',document.visibilityState])"
                    ),
                    "returnByValue": True,
                },
                wait_s=3,
            )
            raw = result.get("result", {}).get("value")
            marker, visibility = json.loads(raw) if isinstance(raw, str) else ("", "")
            return (marker or None), (visibility or None)
        except (CdpError, OSError, TimeoutError, ValueError, KeyError):
            return None, None
        finally:
            await session.close()

    async def reload(self, target: dict[str, Any]) -> None:
        """Load the page again. This only re-runs the userscript; nothing is typed or sent to the site."""
        session = CdpSession(str(target["webSocketDebuggerUrl"]))
        try:
            await session.open()
            await session.call("Page.reload", {"ignoreCache": False}, wait_s=5)
        finally:
            await session.close()

    async def label_pages(self) -> None:
        """Make the title of every web page exactly the profile's name, so the window title shows only that name.

        Only the title text is written, once per pass and only when it differs; nothing else of the page is read or
        touched. A page that loads again, or sets its own title, is labelled again on the next pass.
        """
        if not self.name or not self.cdp_url:
            return
        script = label_script(self.name)
        try:
            targets = await self.targets()
        except (httpx.HTTPError, ValueError):
            return
        for target in targets:
            if not str(target.get("url") or "").startswith(("http://", "https://")):
                continue
            session = CdpSession(str(target["webSocketDebuggerUrl"]))
            try:
                await session.open()
                await session.call("Runtime.evaluate", {"expression": script}, wait_s=3)
            except (CdpError, OSError, TimeoutError, KeyError):
                continue
            finally:
                await session.close()

    def stop(self) -> bool:
        """Close the browser this bridge started. A browser the owner started themselves is never touched."""
        proc = self.process
        if proc is None or proc.poll() is not None:
            return False
        proc.terminate()
        return True

    async def find_target(self, origin: str, tab_key: str) -> dict[str, Any] | None:
        for target in await self.targets():
            url = str(target.get("url") or "")
            parsed = urlparse(url)
            if f"{parsed.scheme}://{parsed.netloc}" != origin:
                continue
            session = CdpSession(str(target["webSocketDebuggerUrl"]))
            try:
                await session.open()
                result = await session.call(
                    "Runtime.evaluate",
                    {"expression": "document.documentElement.dataset.nexusTab || ''", "returnByValue": True},
                    wait_s=3,
                )
                if result.get("result", {}).get("value") == tab_key:
                    return target
            except (CdpError, OSError, TimeoutError):
                continue
            finally:
                await session.close()
        return None

    def find_chrome(self) -> str | None:
        if self.chrome_path:
            return self.chrome_path
        names = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"]
        for name in names:
            found = shutil.which(name)
            if found:
                return found
        if sys.platform == "darwin":
            mac = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
            if os.path.exists(mac):
                return mac
        if sys.platform == "win32":
            for base in (
                os.environ.get("PROGRAMFILES", ""),
                os.environ.get("PROGRAMFILES(X86)", ""),
                os.environ.get("LOCALAPPDATA", ""),
            ):
                candidate = os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")
                if base and os.path.exists(candidate):
                    return candidate
        return None

    async def launch(self, url: str | None) -> dict[str, Any]:
        """Open the managed profile (or a new tab in it). The owner signs in to providers manually."""
        if self.cdp_url and await self.reachable():
            if url:
                async with httpx.AsyncClient(timeout=3) as client:
                    await client.put(f"{self.cdp_url}/json/new?{url}")
            return {"launched": False, "cdp_url": self.cdp_url}
        chrome = self.find_chrome()
        if chrome is None:
            return {"launched": False, "error": "chrome_not_found"}
        if self.user_data_dir is None:
            self.profile_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            write_chrome_profile_name(self.profile_dir, self.name)
            data_args = [f"--user-data-dir={self.profile_dir}"]
        else:
            data_args = [f"--user-data-dir={self.user_data_dir}", f"--profile-directory=NEXUS {self.profile_dir.name}"]
        args = [
            chrome,
            f"--remote-debugging-port={self.cdp_port}",
            "--remote-debugging-address=127.0.0.1",
            *data_args,
            "--no-first-run",
            "--no-default-browser-check",
            # A profile window the owner is not looking at must keep working: Chrome would otherwise throttle the
            # userscript's timers in a hidden or covered window and answers would arrive minutes late.
            "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding",
            "--disable-backgrounding-occluded-windows",
            "--disable-features=IntensiveWakeUpThrottling,CalculateNativeWinOcclusion",
        ]
        if url:
            # A normal tabbed window (not --app): the desktop then groups all profiles under the one Chrome icon.
            args.append(url)
        elif self.name:
            # The window title follows the active page: a start page titled with the profile's name labels the window.
            label = html.escape(self.name)
            page = f"<title>{label}</title><body style='font:24px sans-serif;padding:2em'>{label}"
            args.append("data:text/html;charset=utf-8," + quote(page))
        self.process = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # noqa: S603, ASYNC220
        self.cdp_url = f"http://127.0.0.1:{self.cdp_port}"
        for _ in range(40):
            if await self.reachable():
                return {"launched": True, "cdp_url": self.cdp_url}
            await asyncio.sleep(0.25)
        return {"launched": True, "cdp_url": self.cdp_url, "warning": "debugging port not reachable yet"}


def safe_url(url: str) -> str | None:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    return url.strip()


async def apply_input(session: CdpSession, msg: LiveInput) -> dict[str, Any] | None:
    """Relay one owner input to the page. Returns an optional reply for the app."""
    if isinstance(msg, MouseIn):
        if msg.action == "wheel":
            await session.call(
                "Input.dispatchMouseEvent",
                {"type": "mouseWheel", "x": msg.x, "y": msg.y, "deltaX": msg.delta_x, "deltaY": msg.delta_y},
            )
        else:
            kind = {"move": "mouseMoved", "down": "mousePressed", "up": "mouseReleased"}[msg.action]
            params: dict[str, Any] = {"type": kind, "x": msg.x, "y": msg.y, "button": msg.button}
            if msg.action != "move":
                params["clickCount"] = msg.click_count
            await session.call("Input.dispatchMouseEvent", params)
        return None
    if isinstance(msg, KeyIn):
        params = {"key": msg.key, "code": msg.code}
        if msg.key in KEY_CODES:
            params["windowsVirtualKeyCode"] = KEY_CODES[msg.key]
        if msg.action == "down":
            params["type"] = "keyDown" if msg.text else "rawKeyDown"
            if msg.text:
                params["text"] = msg.text
        else:
            params["type"] = "keyUp"
        await session.call("Input.dispatchKeyEvent", params)
        return None
    if isinstance(msg, TextIn):
        await session.call("Input.insertText", {"text": msg.text})
        return None
    if isinstance(msg, NavigateIn):
        url = safe_url(msg.url)
        if url is None:
            return {"type": "error", "message": "Only http(s) URLs can be opened."}
        await session.call("Page.navigate", {"url": url})
        return None
    if isinstance(msg, HistoryIn):
        history = await session.call("Page.getNavigationHistory")
        index = int(history.get("currentIndex", 0)) + (-1 if msg.direction == "back" else 1)
        entries = history.get("entries") or []
        if 0 <= index < len(entries):
            await session.call("Page.navigateToHistoryEntry", {"entryId": entries[index]["id"]})
        return None
    return None
