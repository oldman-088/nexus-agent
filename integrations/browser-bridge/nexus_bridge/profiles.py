"""Several managed browser profiles, one Chrome per profile (Chrome DevTools Protocol on 127.0.0.1).

Each profile has its own ``--user-data-dir`` (cookies, sign-ins, Tampermonkey) and its own debugging port, so
one agent can use one account while another agent uses a different one. The owner signs in by hand in every
profile; nothing here reads cookies or storage, and nothing rotates or pools accounts.

``BrowserPool`` offers the same methods as ``ManagedBrowser`` (configured, reachable, targets, find_target,
activate, launch), so the live view and the focus action work across all profiles unchanged. The profile named
``default`` is the one the bridge always had: it can be renamed, but not removed.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import socket
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import httpx

from .liveview import ManagedBrowser, write_chrome_profile_name
from .store import _atomic_write
from .ws_userscript import normalize_origin

logger = logging.getLogger("nexus.bridge.profiles")

DEFAULT_PROFILE_ID = "default"
MAX_ACCOUNT = 120
MAX_PROFILES = 16
MAX_NAME = 40
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


class ProfileError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass
class ProfileRecord:
    id: str
    name: str
    port: int
    account: str = ""  # the email of the site account signed in here: a note for the owner, never a password


@dataclass
class GuardConfig:
    """Self-repair of one profile: keep ``url`` open, connected and visible. Off by default."""

    enabled: bool = False
    url: str = ""


def _port_is_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        return sock.connect_ex(("127.0.0.1", port)) != 0


class BrowserPool:
    def __init__(self, default: ManagedBrowser, state_dir: Path, chrome_path: str | None, base_port: int) -> None:
        self.default = default
        self.default_account = ""
        self.default_removed = False  # the built-in profile can be removed from the list; its folder is kept
        self.chrome_path = chrome_path
        env_dir = os.environ.get("NEXUS_CHROME_USER_DATA_DIR")
        self.user_data_dir = Path(env_dir).expanduser() if env_dir else None
        self.base_port = base_port
        self.dir = state_dir
        self.path = state_dir / "browser-profiles.json"
        self.records: dict[str, ProfileRecord] = {}
        self.browsers: dict[str, ManagedBrowser] = {}
        self.guards: dict[str, GuardConfig] = {}
        self.guard_info: dict[str, dict[str, Any]] = {}  # what the guard last did or reported, per profile
        self._load()

    # ------------------------------------------------------------------ persistence
    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.default_removed = bool(raw.get("default_removed"))
            self.default_account = str(raw.get("default_account") or "")[:MAX_ACCOUNT]
            if raw.get("default_name"):
                self.default.name = str(raw["default_name"])[:MAX_NAME]
            for item in raw.get("profiles", []):
                rec = ProfileRecord(
                    id=str(item["id"]),
                    name=str(item["name"])[:MAX_NAME],
                    port=int(item["port"]),
                    account=str(item.get("account") or "")[:MAX_ACCOUNT],
                )
                if _ID_RE.match(rec.id) and rec.id != DEFAULT_PROFILE_ID:
                    self.records[rec.id] = rec
                    self.browsers[rec.id] = self._make(rec)
            for pid, g in (raw.get("guards") or {}).items():
                if (pid == DEFAULT_PROFILE_ID and not self.default_removed) or pid in self.records:
                    self.guards[pid] = GuardConfig(enabled=bool(g.get("enabled")), url=str(g.get("url") or ""))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            logger.warning("browser profile list unreadable; starting with the default profile only")

    def _save(self) -> None:
        payload = {
            "version": 1,
            "default_name": self.default.name,
            "default_removed": self.default_removed,
            "default_account": self.default_account,
            "profiles": [asdict(r) for r in self.records.values()],
            "guards": {pid: asdict(g) for pid, g in self.guards.items()},
        }
        _atomic_write(self.path, json.dumps(payload, indent=1))

    def _make(self, rec: ProfileRecord) -> ManagedBrowser:
        # The debugging URL is known up front, so a Chrome that survived a bridge restart is found again.
        return ManagedBrowser(
            f"http://127.0.0.1:{rec.port}",
            self.chrome_path,
            rec.port,
            self.dir / "profiles" / rec.id,
            rec.name,
            self.user_data_dir,
        )

    def _all(self) -> dict[str, ManagedBrowser]:
        default = {} if self.default_removed else {DEFAULT_PROFILE_ID: self.default}
        return {**default, **self.browsers}

    def _get(self, profile_id: str) -> ManagedBrowser:
        browser = self._all().get(profile_id)
        if browser is None:
            raise ProfileError("profile_not_found", "Unknown profile.", 404)
        return browser

    # ------------------------------------------------------------------ management
    def create(self, name: str) -> ProfileRecord:
        name = " ".join(name.split())[:MAX_NAME]
        if not name:
            raise ProfileError("invalid_name", "The profile needs a name.", 422)
        if len(self.records) + 1 >= MAX_PROFILES:
            raise ProfileError("too_many_profiles", f"At most {MAX_PROFILES} profiles.", 409)
        if self._name_taken(name):
            raise ProfileError("name_taken", "A profile with this name already exists.", 409)
        used = {self.default.cdp_port, *(r.port for r in self.records.values())}
        port = next(
            (p for p in range(self.base_port + 1, self.base_port + 200) if p not in used and _port_is_free(p)), None
        )
        if port is None:
            raise ProfileError("no_free_port", "No free debugging port.", 409)
        rec = ProfileRecord(id=f"p-{uuid.uuid4().hex[:8]}", name=name, port=port)
        self.records[rec.id] = rec
        self.browsers[rec.id] = self._make(rec)
        self._save()
        return rec

    def _name_taken(self, name: str, but: str | None = None) -> bool:
        return any(pid != but and (b.name or "").lower() == name.lower() for pid, b in self._all().items())

    def rename(self, profile_id: str, name: str) -> ProfileRecord:
        rec = self.records.get(profile_id)
        if profile_id == DEFAULT_PROFILE_ID and not self.default_removed:
            rec = ProfileRecord(id=DEFAULT_PROFILE_ID, name=self.default.name or "Default", port=self.default.cdp_port)
        if rec is None:
            raise ProfileError("profile_not_found", "Unknown profile.", 404)
        name = " ".join(name.split())[:MAX_NAME]
        if not name:
            raise ProfileError("invalid_name", "The profile needs a name.", 422)
        if self._name_taken(name, but=profile_id):
            raise ProfileError("name_taken", "A profile with this name already exists.", 409)
        rec.name = name
        self._get(rec.id).name = name
        if self.user_data_dir is None:
            write_chrome_profile_name(self.dir / "profiles" / rec.id, name)
        self._save()
        return rec

    def remove(self, profile_id: str) -> bool:
        """Forget a profile and close its browser if this bridge started it. Its folder (sign-ins) is kept on disk."""
        if profile_id == DEFAULT_PROFILE_ID and not self.default_removed:
            self.default.stop()
            self.default_removed = True
            self.guards.pop(profile_id, None)
            self.guard_info.pop(profile_id, None)
            self._save()
            return True
        if profile_id not in self.records:
            raise ProfileError("profile_not_found", "Unknown profile.", 404)
        self.browsers.pop(profile_id).stop()
        del self.records[profile_id]
        self.guards.pop(profile_id, None)
        self.guard_info.pop(profile_id, None)
        self._save()
        return True

    def set_account(self, profile_id: str, account: str) -> str:
        self._get(profile_id)
        account = " ".join(account.split())[:MAX_ACCOUNT]
        if profile_id == DEFAULT_PROFILE_ID:
            self.default_account = account
        else:
            self.records[profile_id].account = account
        self._save()
        return account

    def set_guard(self, profile_id: str, enabled: bool, url: str) -> GuardConfig:
        self._get(profile_id)
        origin = normalize_origin(url) if url.strip() else None
        if enabled and origin is None:
            raise ProfileError("invalid_url", "The guard needs the http(s) address to keep open.", 422)
        cfg = GuardConfig(enabled=enabled, url=url.strip() if origin else "")
        self.guards[profile_id] = cfg
        self._save()
        return cfg

    async def label_all(self) -> None:
        """Put each profile's name in its pages' titles, for every profile including ones created later."""
        for browser in self._all().values():
            await browser.label_pages()

    async def launch_profile(self, profile_id: str, url: str | None) -> dict[str, Any]:
        return await self._get(profile_id).launch(url)

    async def close_profile(self, profile_id: str) -> dict[str, Any]:
        """Close a profile's browser. Its self-repair is switched off first, or the guard would reopen it."""
        browser = self._get(profile_id)
        guard = self.guards.get(profile_id)
        if guard is not None and guard.enabled:
            self.guards[profile_id] = GuardConfig(enabled=False, url=guard.url)
            self._save()
        return {"closed": await browser.close()}

    async def status(self, tab_origins: set[str]) -> list[dict[str, Any]]:
        """Every profile with whether it runs and which userscript tabs (by ``tab_key``) it holds."""

        async def one(pid: str, browser: ManagedBrowser) -> dict[str, Any]:
            running = False
            keys: list[str] = []
            try:
                targets = await browser.targets() if browser.configured else []
                running = browser.configured
            except (httpx.HTTPError, ValueError):
                targets = []
            for target in targets:
                url = str(target.get("url") or "")
                m = re.match(r"^(https?://[^/]+)", url)
                if m and m.group(1) in tab_origins:
                    key = await browser.tab_marker(target)
                    if key:
                        keys.append(key)
            rec = self.records.get(pid)
            return {
                "id": pid,
                "name": browser.name or "Default",
                "is_default": rec is None,
                "account": self.default_account if rec is None else rec.account,
                "port": browser.cdp_port,
                "running": running,
                "managed": browser.process is not None and browser.process.poll() is None,
                "page_count": len(targets),
                "tab_keys": keys,
                "guard": {
                    "enabled": self.guards.get(pid, GuardConfig()).enabled,
                    "url": self.guards.get(pid, GuardConfig()).url,
                    **{k: self.guard_info.get(pid, {}).get(k) for k in ("last_action", "last_alert", "at")},
                },
            }

        rows = list(await asyncio.gather(*(one(pid, b) for pid, b in self._all().items())))
        # The built-in profile is listed after the ones the owner created.
        return sorted(rows, key=lambda row: row["is_default"])

    # ------------------------------------------------------------------ ManagedBrowser-compatible surface
    @property
    def configured(self) -> bool:
        return any(b.configured for b in self._all().values())

    async def reachable(self) -> bool:
        results = await asyncio.gather(*(b.reachable() for b in self._all().values() if b.configured))
        return any(results)

    async def targets(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for pid, browser in self._all().items():
            if not browser.configured:
                continue
            try:
                out.extend({**t, "_profile": pid} for t in await browser.targets())
            except (httpx.HTTPError, ValueError):
                continue
        return out

    async def activate(self, target_id: str) -> None:
        for browser in self._all().values():
            if browser.configured:
                with contextlib.suppress(httpx.HTTPError):
                    await browser.activate(target_id)

    async def find_target(self, origin: str, tab_key: str) -> dict[str, Any] | None:
        for browser in self._all().values():
            if not browser.configured:
                continue
            try:
                found = await browser.find_target(origin, tab_key)
            except (httpx.HTTPError, ValueError):
                continue
            if found is not None:
                return found
        return None

    async def launch(self, url: str | None) -> dict[str, Any]:
        target = next(iter(self._all().values()), self.default)
        return await target.launch(url)
