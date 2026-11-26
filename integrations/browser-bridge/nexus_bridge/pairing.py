"""One-time pairing codes and device credentials."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
import uuid
from dataclasses import dataclass

from .store import DeviceRecord, StateStore

# No 0/O, 1/I/L: easy to read and type.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def secret_matches(value: str, expected_hash: str) -> bool:
    return hmac.compare_digest(hash_secret(value), expected_hash)


@dataclass
class PairingCode:
    code: str
    expires_at: float
    attempts: int = 0


class PairingError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class PairingManager:
    """At most one active code. A code is single use, expires after ``ttl_s`` and dies after too many bad tries."""

    def __init__(self, store: StateStore, ttl_s: int, max_attempts: int) -> None:
        self.store = store
        self.ttl_s = ttl_s
        self.max_attempts = max_attempts
        self._active: PairingCode | None = None

    def now(self) -> float:
        return time.time()

    def create_code(self) -> PairingCode:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        self._active = PairingCode(code=code, expires_at=self.now() + self.ttl_s)
        return self._active

    def active(self) -> PairingCode | None:
        if self._active and self._active.expires_at <= self.now():
            self._active = None
        return self._active

    def cancel(self) -> None:
        self._active = None

    def redeem(self, code: str, device_name: str) -> tuple[DeviceRecord, str]:
        active = self.active()
        if active is None:
            raise PairingError("no_active_code")
        normalized = code.strip().upper()
        if not hmac.compare_digest(normalized, active.code):
            active.attempts += 1
            if active.attempts >= self.max_attempts:
                self._active = None
            raise PairingError("bad_code")
        self._active = None  # single use
        credential = secrets.token_urlsafe(32)
        device = DeviceRecord(
            device_id=f"dev_{uuid.uuid4().hex[:16]}",
            name=(device_name or "Browser").strip()[:80] or "Browser",
            credential_hash=hash_secret(credential),
            created_at=self.now(),
        )
        self.store.state.devices[device.device_id] = device
        self.store.save()
        return device, credential

    def rotate(self, device_id: str) -> str:
        device = self.store.state.devices[device_id]
        credential = secrets.token_urlsafe(32)
        device.credential_hash = hash_secret(credential)
        self.store.save()
        return credential


class SessionTokens:
    """Short-lived session tokens, renewed on every heartbeat. The previous token stays valid for one renewal."""

    def __init__(self, ttl_s: int) -> None:
        self.ttl_s = ttl_s
        self._tokens: dict[str, tuple[str, float]] = {}  # tab_id -> (hash, expires_at)
        self._previous: dict[str, tuple[str, float]] = {}

    def issue(self, tab_id: str) -> str:
        token = secrets.token_urlsafe(24)
        if tab_id in self._tokens:
            self._previous[tab_id] = self._tokens[tab_id]
        self._tokens[tab_id] = (hash_secret(token), time.time() + self.ttl_s)
        return token

    def check(self, tab_id: str, token: str) -> bool:
        now = time.time()
        for table in (self._tokens, self._previous):
            entry = table.get(tab_id)
            if entry and entry[1] > now and secret_matches(token, entry[0]):
                return True
        return False

    def drop(self, tab_id: str) -> None:
        self._tokens.pop(tab_id, None)
        self._previous.pop(tab_id, None)
