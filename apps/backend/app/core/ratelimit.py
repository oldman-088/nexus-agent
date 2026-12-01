"""A small sliding-window limit per caller, to stop runaway clients and password guessing floods."""

from __future__ import annotations

import hashlib
import time
from collections import deque

WINDOW_S = 60.0
MAX_CALLERS = 5000


class RateLimiter:
    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute  # 0 turns the limit off
        self._calls: dict[str, deque[float]] = {}

    @staticmethod
    def key(client: str, authorization: str | None) -> str:
        # the token itself is never kept
        return hashlib.sha256(authorization.encode()).hexdigest() if authorization else f"ip:{client}"

    def allow(self, key: str, now: float | None = None) -> float:
        """0 when allowed, otherwise the seconds to wait."""
        if self.per_minute <= 0:
            return 0.0
        now = now if now is not None else time.monotonic()
        calls = self._calls.get(key)
        if calls is None:
            if len(self._calls) >= MAX_CALLERS:
                self._calls = {k: v for k, v in self._calls.items() if v and v[-1] > now - WINDOW_S}
            calls = self._calls.setdefault(key, deque())
        while calls and calls[0] <= now - WINDOW_S:
            calls.popleft()
        if len(calls) >= self.per_minute:
            return max(1.0, calls[0] + WINDOW_S - now)
        calls.append(now)
        return 0.0
