"""One limit on simultaneous requests per provider connection.

A connection that can serve one request at a time (a local model, a browser tab) must not be sent a second one while
the first runs: the second would wait inside the provider, and its read timeout would start counting from the moment it
was sent, not from the moment it began to be served. The gate holds a request back *before* it is sent, so time spent
in the queue is never part of a provider's response time, and a waiting task keeps showing signs of life.

The slot is also taken by ``connection_slot`` when a caller wants its own timeout to start after the wait."""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
from collections.abc import AsyncIterator, Callable
from typing import Any

from .base import (
    ConnectionCapabilities,
    ConnectionHealth,
    ConnectionKind,
    GenerationChunk,
    GenerationRequest,
    GenerationResult,
    ModelConnection,
)

WAIT_TICK_S = 5.0  # how often a waiting request tells its caller it is still alive

# Called while a request waits for its slot (the mission engine marks the task as alive, so a queue is not a stall).
waiting_hook: contextvars.ContextVar[Callable[[], None] | None] = contextvars.ContextVar(
    "nexus_wait_hook", default=None
)
_held: contextvars.ContextVar[frozenset[str]] = contextvars.ContextVar("nexus_held_slots", default=frozenset())


class ConnectionGate:
    def __init__(self) -> None:
        self._active: dict[str, int] = {}
        self._queue: dict[str, list[asyncio.Future[None]]] = {}
        self.max_seen: dict[
            str, int
        ] = {}  # the most requests ever in flight at once, per connection (for tests/status)

    def active(self, connection_id: str) -> int:
        return self._active.get(connection_id, 0)

    def waiting(self, connection_id: str) -> int:
        return len(self._queue.get(connection_id, []))

    @contextlib.asynccontextmanager
    async def slot(self, connection_id: str, limit: int) -> AsyncIterator[None]:
        if connection_id in _held.get():  # this task already holds the slot (a caller took it for its own timeout)
            yield
            return
        await self._acquire(connection_id, max(1, limit))
        token = _held.set(_held.get() | {connection_id})
        try:
            yield
        finally:
            _held.reset(token)
            self._release(connection_id)

    async def _acquire(self, cid: str, limit: int) -> None:
        queue = self._queue.setdefault(cid, [])
        if self._active.get(cid, 0) < limit and not queue:
            self._take(cid)
            return
        fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        queue.append(fut)
        try:
            while True:
                try:  # shield: a tick must not cancel the wait itself
                    await asyncio.wait_for(asyncio.shield(fut), WAIT_TICK_S)
                    break
                except TimeoutError:
                    hook = waiting_hook.get()
                    if hook is not None:
                        hook()
                    self._wake(cid, limit)
        except BaseException:
            if fut in queue:
                queue.remove(fut)
            elif fut.done() and not fut.cancelled():
                self._release(cid)  # the slot was already handed over to this cancelled waiter
            raise
        # handed over by _release: the slot is already counted for this request

    def _take(self, cid: str) -> None:
        n = self._active.get(cid, 0) + 1
        self._active[cid] = n
        self.max_seen[cid] = max(self.max_seen.get(cid, 0), n)

    def _wake(self, cid: str, limit: int) -> None:
        queue = self._queue.get(cid, [])
        while queue and self._active.get(cid, 0) < limit:
            fut = queue.pop(0)
            if not fut.done():
                self._take(cid)
                fut.set_result(None)

    def _release(self, cid: str) -> None:
        self._active[cid] = max(0, self._active.get(cid, 0) - 1)
        queue = self._queue.get(cid, [])
        while queue:  # first come, first served: the oldest waiter takes the freed slot
            fut = queue.pop(0)
            if not fut.done():
                self._take(cid)
                fut.set_result(None)
                break


class GatedConnection:
    """A connection whose requests go through the gate. Everything else is the wrapped connection's own."""

    def __init__(self, inner: ModelConnection, gate: ConnectionGate, configured_limit: int | None = None) -> None:
        self.inner = inner
        self.gate = gate
        self.id = inner.id
        # What is really shared: two browser connections on one profile type into one tab, so they take turns too.
        self.key = str(getattr(inner, "slot_key", None) or inner.id)
        self.kind: ConnectionKind = inner.kind
        self._configured = configured_limit
        self._limit: int | None = None

    def __getattr__(self, name: str) -> Any:  # guarantee, lookup, command, delivery...
        return getattr(self.__dict__["inner"], name)

    async def limit(self) -> int:
        if self._limit is None:
            if self._configured:
                self._limit = self._configured
            else:
                try:
                    self._limit = max(1, int((await self.inner.capabilities()).max_concurrency))
                except Exception:  # unknown capacity: the safe answer is one at a time
                    self._limit = 1
        return self._limit

    def slot(self) -> contextlib.AbstractAsyncContextManager[None]:
        return _LazySlot(self)

    async def capabilities(self) -> ConnectionCapabilities:
        caps = await self.inner.capabilities()
        return caps.model_copy(update={"max_concurrency": await self.limit()})

    async def health(self) -> ConnectionHealth:
        return await self.inner.health()

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        async with self.slot():
            return await self.inner.generate(request)

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        async with self.slot():
            async for chunk in self.inner.stream(request):
                yield chunk


class _LazySlot:
    def __init__(self, conn: GatedConnection) -> None:
        self.conn = conn
        self._cm: contextlib.AbstractAsyncContextManager[None] | None = None

    async def __aenter__(self) -> None:
        self._cm = self.conn.gate.slot(self.conn.key, await self.conn.limit())
        await self._cm.__aenter__()

    async def __aexit__(self, *exc: Any) -> None:
        assert self._cm is not None
        await self._cm.__aexit__(*exc)


def connection_slot(conn: Any) -> contextlib.AbstractAsyncContextManager[None]:
    """Wait for the connection's turn, so that a timeout started afterwards measures only the provider (no-op for a
    connection that is not gated)."""
    slot = getattr(conn, "slot", None) if isinstance(conn, GatedConnection) else None
    return slot() if slot is not None else contextlib.nullcontext()
