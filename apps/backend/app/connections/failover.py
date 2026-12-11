"""Fallback connections: when the main connection fails before it said anything, try the next one (from AATM's router).

Rules, taken from AATM and kept strict:
* a failure that may have delivered the prompt (``uncertain``) is never retried elsewhere, so nothing is sent twice;
  a later try through the same wrapper goes only to the connection that is in doubt;
* a page that needs a person (check, sign-in, terms) is never worked around: the run pauses as before;
* a connection with different tool support is skipped, because the prompt was built for the first one;
* once any text has streamed, there is no switch.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable

from .base import (
    ConnectionCapabilities,
    ConnectionFailure,
    ConnectionHealth,
    ConnectionKind,
    GenerationChunk,
    GenerationRequest,
    GenerationResult,
    ModelConnection,
    collect,
)

logger = logging.getLogger("nexus.connections.failover")

# Codes that mean "ask a person" or "stop": never routed around.
NEVER_FAILOVER = frozenset(
    {"USER_ACTION_REQUIRED", "waiting_for_user", "CANCELLED", "SESSION_EXPIRED", "empty_prompt", "prompt_too_large"}
)
# Codes that mean "this connection cannot answer now": worth trying another.
ALWAYS_FAILOVER = frozenset(
    {"key_rejected", "endpoint_unreachable", "bridge_unavailable", "model_not_found", "rate_limited", "RATE_LIMITED"}
)

Builder = Callable[[], Awaitable[ModelConnection]]


def may_fail_over(exc: ConnectionFailure) -> bool:
    if exc.uncertain or exc.code in NEVER_FAILOVER:
        return False
    return exc.retryable or exc.code in ALWAYS_FAILOVER


class FailoverConnection:
    """The first connection that answers, in order. Looks like one connection to the rest of the program."""

    def __init__(self, primary: ModelConnection, fallbacks: list[tuple[str, Builder]]) -> None:
        self.primary = primary
        self.fallbacks = fallbacks
        self.id = primary.id
        self.kind: ConnectionKind = primary.kind
        self.delivery: str = getattr(primary, "delivery", "unsafe")
        self.used: str = primary.id  # who produced the last answer
        # The same, but only when it was a fallback: None when the primary itself answered.
        self.fallback_used: str | None = None
        self._in_doubt: tuple[str, ModelConnection] | None = None

    @property
    def in_doubt_id(self) -> str | None:
        """The connection a request may have reached, if any."""
        return self._in_doubt[0] if self._in_doubt else None

    async def capabilities(self) -> ConnectionCapabilities:
        return await self.primary.capabilities()

    async def health(self) -> ConnectionHealth:
        return await self.primary.health()

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        return await collect(self.stream(request))

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        wanted = (await self.primary.capabilities()).native_tool_calling
        candidates: list[tuple[str, Builder | None]] = [(self.primary.id, None), *self.fallbacks]
        self.fallback_used = None
        if self._in_doubt is not None:  # an earlier try may have reached it: nobody else gets this request
            cid, conn = self._in_doubt
            async for chunk in conn.stream(request):
                yield chunk
            self.used = cid
            self.fallback_used = None if cid == self.primary.id else cid
            return
        last: ConnectionFailure | None = None
        for index, (cid, build) in enumerate(candidates):
            try:
                conn = self.primary if build is None else await build()
                if build is not None and (await conn.capabilities()).native_tool_calling != wanted:
                    logger.info("failover skips %s: different tool support", cid)
                    continue
            except ConnectionFailure as exc:
                last = exc
                continue
            spoke = False
            try:
                async for chunk in conn.stream(request):
                    spoke = spoke or bool(chunk.text)
                    yield chunk
                self.used = cid
                self.fallback_used = None if build is None else cid
                return
            except ConnectionFailure as exc:
                last = exc
                if exc.uncertain:
                    self._in_doubt = (cid, conn)
                if spoke or not may_fail_over(exc) or index == len(candidates) - 1:
                    raise
                logger.info("failover from %s to the next connection after %s", cid, exc.code)
        if last is not None:
            raise last
        raise ConnectionFailure("no_connection", "No connection could answer.")
