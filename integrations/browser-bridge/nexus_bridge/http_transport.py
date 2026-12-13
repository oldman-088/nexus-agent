"""HTTP transport for the userscript, used when the provider page's CSP forbids a WebSocket to 127.0.0.1.

The userscript manager's ``GM_xmlhttpRequest`` is not bound by the page's CSP, so the same protocol runs over three
requests instead of a socket: ``open`` (starts a virtual socket), ``send`` (page -> bridge) and a long ``poll``
(bridge -> page). The virtual socket feeds the very same handler as a real WebSocket, so pairing, auth, the origin
check and every message stay identical.

A web page cannot call these routes: they need the custom ``X-Nexus-Origin`` header, which makes a browser send a CORS
preflight that the bridge refuses for any origin but the NEXUS app. Only a userscript manager can set it.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.websockets import WebSocketDisconnect

from .hub import Hub
from .ws_userscript import handle_userscript

logger = logging.getLogger("nexus.bridge.http")

POLL_WAIT_S = 25.0
IDLE_CLOSE_S = 90.0  # no poll for this long: the page is gone
MAX_SESSIONS = 32


class VirtualSocket:
    """Just the part of ``WebSocket`` that ``handle_userscript`` and the hub use."""

    def __init__(self, origin: str) -> None:
        self.headers = {"origin": origin}
        self.inbox: asyncio.Queue[str | None] = asyncio.Queue()
        self.outbox: asyncio.Queue[str] = asyncio.Queue()
        self.closed: dict[str, Any] | None = None
        self.ended = asyncio.Event()  # wakes a waiting poll: a close queues no message
        self.last_poll = time.monotonic()

    async def accept(self) -> None:
        return None

    async def receive_text(self) -> str:
        item = await self.inbox.get()
        if item is None:
            raise WebSocketDisconnect(code=1000)
        return item

    async def send_text(self, data: str) -> None:
        if self.closed is not None:
            raise RuntimeError("closed")
        await self.outbox.put(data)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        if self.closed is None:
            self.closed = {"code": code, "reason": reason}
        self.ended.set()
        self.inbox.put_nowait(None)

    async def next_message(self, wait_s: float) -> str | None:
        """The next queued message, or None once the socket is closed or nothing came within ``wait_s``."""
        message = asyncio.ensure_future(self.outbox.get())
        ended = asyncio.ensure_future(self.ended.wait())
        try:
            await asyncio.wait({message, ended}, timeout=wait_s, return_when=asyncio.FIRST_COMPLETED)
            return message.result() if message.done() else None
        finally:
            message.cancel()
            ended.cancel()


class HttpSessions:
    def __init__(self) -> None:
        self.sockets: dict[str, VirtualSocket] = {}
        self.tasks: dict[str, asyncio.Task[None]] = {}

    def drop(self, sid: str) -> None:
        self.sockets.pop(sid, None)
        self.tasks.pop(sid, None)


def build_http_router(hub: Hub) -> APIRouter:
    router = APIRouter(prefix="/v1/userscript/http")
    sessions = HttpSessions()

    def need_marker(request: Request) -> str:
        origin = request.headers.get("x-nexus-origin")
        if not origin:
            raise HTTPException(status_code=403, detail={"code": "forbidden", "message": "Userscript only."})
        return origin

    def get(sid: str) -> VirtualSocket:
        sock = sessions.sockets.get(sid)
        if sock is None:
            raise HTTPException(status_code=404, detail={"code": "no_session", "message": "Unknown session."})
        return sock

    async def run(sid: str, sock: VirtualSocket) -> None:
        try:
            await handle_userscript(hub, sock)  # type: ignore[arg-type]
        finally:
            if sock.closed is None:
                sock.closed = {"code": 1000, "reason": ""}
            sock.ended.set()
            # leave the socket for one last poll to read the close code, then forget it
            await asyncio.sleep(POLL_WAIT_S + 5)
            sessions.drop(sid)

    @router.post("/open")
    async def open_session(request: Request) -> dict[str, str]:
        origin = need_marker(request)
        if len(sessions.sockets) >= MAX_SESSIONS:
            raise HTTPException(status_code=429, detail={"code": "too_many", "message": "Too many sessions."})
        sid = uuid.uuid4().hex
        sock = VirtualSocket(origin)
        sessions.sockets[sid] = sock
        sessions.tasks[sid] = asyncio.create_task(run(sid, sock))
        return {"sid": sid}

    @router.post("/{sid}/send")
    async def send(sid: str, request: Request) -> dict[str, bool]:
        need_marker(request)
        sock = get(sid)
        text = (await request.body()).decode("utf-8", errors="replace")
        if len(text) > 2_000_000:
            raise HTTPException(status_code=413, detail={"code": "too_large", "message": "Message too large."})
        if sock.closed is not None:
            # Saying "ok" would make the page forget a result that is never read.
            raise HTTPException(status_code=410, detail={"code": "closed", "message": "Session closed."})
        sock.inbox.put_nowait(text)
        return {"ok": True}

    @router.get("/{sid}/poll")
    async def poll(sid: str, request: Request) -> dict[str, Any]:
        need_marker(request)
        sock = get(sid)
        sock.last_poll = time.monotonic()
        messages: list[str] = []
        first = await sock.next_message(POLL_WAIT_S)
        if first is not None:
            messages.append(first)
        while not sock.outbox.empty() and len(messages) < 200:
            messages.append(sock.outbox.get_nowait())
        closed = sock.closed if sock.outbox.empty() else None
        return {"messages": messages, "closed": closed}

    @router.post("/{sid}/close")
    async def close(sid: str, request: Request) -> dict[str, bool]:
        need_marker(request)
        sock = sessions.sockets.get(sid)
        if sock is not None:
            await sock.close(1000, "client closed")
        return {"ok": True}

    async def reaper() -> None:
        while True:
            await asyncio.sleep(15)
            now = time.monotonic()
            for sock in list(sessions.sockets.values()):
                if sock.closed is None and now - sock.last_poll > IDLE_CLOSE_S:
                    logger.info("http userscript session idle, closing")
                    await sock.close(1001, "idle")

    router.reaper = reaper  # type: ignore[attr-defined]
    return router
