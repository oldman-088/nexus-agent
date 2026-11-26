"""Small persistent state for the bridge (JSON file, mode 0600, atomic replace).

Holds only hashes of credentials, never the credentials themselves. Phase 2 moves the owner-facing parts
(devices, connections, terms confirmations) into the backend database.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import secrets
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger("nexus.bridge.store")


@dataclass
class DeviceRecord:
    device_id: str
    name: str
    credential_hash: str
    created_at: float
    last_seen_at: float | None = None


@dataclass
class TermsConfirmation:
    adapter_id: str
    confirmed_at: float
    origins: list[str]


@dataclass
class SavedConnection:
    connection_id: str
    name: str
    device_id: str
    tab_key: str
    adapter_id: str
    created_at: float


@dataclass
class BridgeState:
    devices: dict[str, DeviceRecord] = field(default_factory=dict)
    terms: dict[str, TermsConfirmation] = field(default_factory=dict)
    connections: dict[str, SavedConnection] = field(default_factory=dict)


class StateStore:
    def __init__(self, state_dir: Path) -> None:
        self.dir = state_dir
        self.path = state_dir / "state.json"
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.state = self._load()

    def _load(self) -> BridgeState:
        if not self.path.exists():
            return BridgeState()
        try:
            raw: dict[str, Any] = json.loads(self.path.read_text(encoding="utf-8"))
            return BridgeState(
                devices={k: DeviceRecord(**v) for k, v in raw.get("devices", {}).items()},
                terms={k: TermsConfirmation(**v) for k, v in raw.get("terms", {}).items()},
                connections={k: SavedConnection(**v) for k, v in raw.get("connections", {}).items()},
            )
        except (OSError, ValueError, TypeError):
            logger.warning("bridge state file unreadable; starting empty")
            return BridgeState()

    def save(self) -> None:
        payload = {
            "version": 1,
            "devices": {k: asdict(v) for k, v in self.state.devices.items()},
            "terms": {k: asdict(v) for k, v in self.state.terms.items()},
            "connections": {k: asdict(v) for k, v in self.state.connections.items()},
        }
        _atomic_write(self.path, json.dumps(payload, indent=1))

    def api_token(self) -> str:
        """The local API token for the backend/app. Created once, file mode 0600."""
        path = self.dir / "api-token"
        if path.exists():
            token = path.read_text(encoding="utf-8").strip()
            if len(token) >= 32:
                return token
        token = secrets.token_urlsafe(32)
        _atomic_write(path, token)
        return token


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise
