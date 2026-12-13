"""Session registry, per-tab request queues and the app event fan-out.

Invariants:
* one in-flight provider request per tab (the tab worker runs one request at a time);
* read-only commands and ``stop`` bypass the queue, so they also run while a tab waits for a human;
* a request whose submission state is unknown after a disconnect becomes ``uncertain`` and is never resent;
* prompt/response text is never logged (only ids, lengths, durations and states).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
import uuid
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from typing import Any, Literal, cast

from fastapi import WebSocket

from .adapters import AdapterRegistry
from .config import Settings
from .idempotency import IdempotencyStore, Record, payload_digest
from .pairing import PairingManager, SessionTokens
from .protocol import (
    AGENT_COMMANDS,
    BLOCKED_STATES,
    MAX_EVENTS_PER_TAB,
    MAX_PROMPT_CHARS,
    MAX_RESPONSE_CHARS,
    QUEUE_BYPASS_COMMANDS,
    READ_ONLY_COMMANDS,
    AgentCommandName,
    AgentPageState,
    CloseCode,
    CommandOut,
    ErrorCode,
    PromptOut,
    TabState,
)
from .store import StateStore

logger = logging.getLogger("nexus.bridge.hub")

RequestStatus = Literal["queued", "running", "completed", "failed", "cancelled", "uncertain"]
FINAL_STATUSES = frozenset({"completed", "failed", "cancelled", "uncertain"})
MAX_FINISHED_REQUESTS = 500
REPO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}")


class HubError(Exception):
    def __init__(self, code: str, message: str, http_status: int) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def _now() -> float:
    return time.time()


def same_question(shown: str, sent: str) -> bool:
    """Whether the question a page shows is the prompt that was sent.

    A page renders markdown and re-wraps lines, so only letters and digits are compared: the ends must be equal (the
    newest words of a conversation are at its end) and the lengths nearly so.
    """
    a = "".join(c for c in shown if c.isalnum())
    b = "".join(c for c in sent if c.isalnum())
    return bool(a) and abs(len(a) - len(b)) <= max(3, len(b) // 50) and a[-200:] == b[-200:]


@dataclass
class BridgeRequest:
    request_id: str
    idempotency_key: str
    tab_id: str
    kind: Literal["prompt", "command"]
    timeout_ms: int
    text: str | None = None
    command: str | None = None
    args: dict[str, Any] = field(default_factory=dict)
    status: RequestStatus = "queued"
    content: str = ""
    data: dict[str, Any] | None = None
    error: dict[str, str] | None = None
    created_at: float = field(default_factory=_now)
    started_at: float | None = None
    finished_at: float | None = None
    dispatched: bool = False
    done: asyncio.Event = field(default_factory=asyncio.Event)

    @property
    def final(self) -> bool:
        return self.status in FINAL_STATUSES

    def duration_ms(self) -> int:
        if self.started_at is None:
            return 0
        end = self.finished_at or _now()
        return int((end - self.started_at) * 1000)

    def summary(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "idempotency_key": self.idempotency_key,
            "tab_id": self.tab_id,
            "kind": self.kind,
            "command": self.command,
            "status": self.status,
            "prompt_chars": len(self.text or ""),
            "content_chars": len(self.content),
            "error": self.error,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_ms": self.duration_ms(),
        }


@dataclass
class TabSession:
    tab_id: str
    device_id: str
    tab_key: str
    adapter_id: str
    origin: str
    page_url: str = ""
    page_title: str = ""
    script_version: str = ""
    state: TabState = TabState.CONNECTING
    agent_state: AgentPageState | None = None
    waiting_reason: str | None = None
    ws: WebSocket | None = None
    connection_id: str | None = None
    connected_at: float | None = None
    last_seen: float | None = None
    last_error: str | None = None
    queue: list[BridgeRequest] = field(default_factory=list)
    current: BridgeRequest | None = None
    side: dict[str, BridgeRequest] = field(default_factory=dict)  # queue-bypass commands in flight
    page_ok_since: float | None = None  # monotonic time since the page last reported no human check
    events: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=MAX_EVENTS_PER_TAB))
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    worker: asyncio.Task[None] | None = None
    resume_timer: asyncio.TimerHandle | None = None  # ends a request as uncertain if the page does not come back

    def record(self, kind: str, detail: str | None = None) -> None:
        self.events.append({"ts": _now(), "kind": kind[:48], "detail": (detail or "")[:200] or None})

    @property
    def blocked(self) -> bool:
        return self.state in BLOCKED_STATES

    def summary(self, *, events: bool = False) -> dict[str, Any]:
        data: dict[str, Any] = {
            "tab_id": self.tab_id,
            "device_id": self.device_id,
            "adapter_id": self.adapter_id,
            "origin": self.origin,
            "page_url": self.page_url,
            "page_title": self.page_title,
            "script_version": self.script_version,
            "state": self.state.value,
            "agent_state": self.agent_state.value if self.agent_state else None,
            "waiting_reason": self.waiting_reason,
            "connected": self.ws is not None,
            "last_seen": self.last_seen,
            "last_error": self.last_error,
            "current_request_id": self.current.request_id if self.current else None,
            "queue": [r.request_id for r in self.queue],
        }
        if events:
            data["events"] = list(self.events)
        return data


class Hub:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.store = StateStore(settings.state_dir)
        self.adapters = AdapterRegistry(settings.adapters_dir, settings.adapter_schema, self.store)
        self.pairing = PairingManager(self.store, settings.pairing_ttl_s, settings.pairing_max_attempts)
        self.sessions = SessionTokens(settings.session_ttl_s)
        self.api_token = self.store.api_token()
        self.tabs: dict[str, TabSession] = {}
        self.requests: OrderedDict[str, BridgeRequest] = OrderedDict()
        # Durable: a key keeps its meaning across restarts of the bridge, the backend, the browser and the userscript.
        self.idem = IdempotencyStore(settings.state_dir, settings.idempotency_retention_s)
        recovered = self.idem.recover()
        if recovered["uncertain"] or recovered["cancelled"]:
            logger.warning("restart recovery: %s", recovered)
        self.idem.prune()
        self.subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self.pending_pairing_tabs: dict[str, dict[str, Any]] = {}
        self.started_at = _now()

    # ------------------------------------------------------------------ app events
    def publish(self, event_type: str, payload: dict[str, Any]) -> None:
        message = {"type": event_type, "ts": _now(), "payload": payload}
        for queue in list(self.subscribers):
            if queue.qsize() > 1000:  # slow client: drop it rather than grow without bound
                self.subscribers.discard(queue)
                continue
            queue.put_nowait(message)

    def publish_tab(self, tab: TabSession) -> None:
        self.publish("tab.updated", tab.summary())

    def publish_request(self, req: BridgeRequest) -> None:
        self.publish("request.updated", req.summary())

    def publish_pairing(self) -> None:
        active = self.pairing.active()
        self.publish(
            "pairing.updated",
            {
                "active": active is not None,
                "expires_at": active.expires_at if active else None,
                "waiting_tabs": len(self.pending_pairing_tabs),
            },
        )

    # ------------------------------------------------------------------ tabs
    @staticmethod
    def tab_id_for(device_id: str, tab_key: str) -> str:
        return f"tab_{uuid.uuid5(uuid.NAMESPACE_URL, device_id + ':' + tab_key).hex[:16]}"

    def get_tab(self, tab_id: str) -> TabSession:
        tab = self.tabs.get(tab_id)
        if tab is None:
            raise HubError("tab_not_found", "Unknown tab.", 404)
        return tab

    def set_state(self, tab: TabSession, state: TabState, reason: str | None = None) -> None:
        if tab.state == state and tab.waiting_reason == reason:
            return
        previous = tab.state
        tab.state = state
        tab.waiting_reason = reason if state in BLOCKED_STATES or state == TabState.PROVIDER_UNAVAILABLE else None
        tab.record(f"state:{state.value}", reason)
        logger.info("tab state tab=%s %s->%s", tab.tab_id, previous.value, state.value)
        tab.wake.set()
        self.publish_tab(tab)

    def idle_state(self, tab: TabSession) -> TabState:
        if tab.ws is None:
            return TabState.DISCONNECTED
        return TabState.BUSY if tab.current is not None else TabState.READY

    def attach(self, tab: TabSession) -> None:
        if tab.worker is None or tab.worker.done():
            tab.worker = asyncio.get_running_loop().create_task(self._tab_worker(tab))

    def on_disconnect(self, tab: TabSession, connection_id: str) -> None:
        if tab.connection_id != connection_id:
            return
        tab.ws = None
        tab.connection_id = None
        self.sessions.drop(tab.tab_id)
        tab.record("disconnected")
        # A dispatched request's submission state is now unknown. It is never resent automatically. A prompt gets a
        # short grace period first: a page that reloads mid-answer (the Arena agent does) may reconnect and finish it.
        current = tab.current
        if current is not None and current.dispatched and not current.final:
            grace = self.settings.resume_grace_s
            if current.kind == "prompt" and grace > 0:
                self._cancel_resume_timer(tab)
                tab.resume_timer = asyncio.get_running_loop().call_later(grace, self.expire_uncertain, tab, current)
            else:
                self.expire_uncertain(tab, current)
        for req in list(tab.side.values()):
            self._finish(
                req, "failed", error={"code": ErrorCode.TAB_DISCONNECTED.value, "message": "Tab disconnected."}
            )
        tab.side.clear()
        if tab.blocked:
            tab.record("disconnected while blocked")
            self.publish_tab(tab)
        else:
            self.set_state(tab, TabState.DISCONNECTED)

    def _cancel_resume_timer(self, tab: TabSession) -> None:
        if tab.resume_timer is not None:
            tab.resume_timer.cancel()
            tab.resume_timer = None

    def expire_uncertain(self, tab: TabSession, req: BridgeRequest) -> None:
        """The request's submission state stays unknown: it ends as ``uncertain`` and is never resent."""
        self._cancel_resume_timer(tab)
        if req.final or tab.current is not req:
            return
        self._finish(
            req,
            "uncertain",
            error={
                "code": ErrorCode.UNCERTAIN_SUBMISSION.value,
                "message": "The tab disconnected while the request was running; it was not resent.",
            },
        )

    def on_reconnect_inflight(self, tab: TabSession, request_id: str, resuming: bool) -> bool:
        """A page that reloaded while working on ``request_id`` says hello. True if the request keeps running."""
        req = tab.current
        if req is None or req.request_id != request_id or req.final:
            return False
        if resuming:
            self._cancel_resume_timer(tab)
            tab.record("resumed after reload", request_id)
            return True
        self.expire_uncertain(tab, req)
        return False

    async def resume(self, tab_id: str) -> TabSession:
        """A human resolved the issue in the tab. The page re-checks and reports again if it is still there."""
        tab = self.get_tab(tab_id)
        tab.record("resumed", "by the owner")
        self.set_state(tab, self.idle_state(tab))
        if tab.ws is not None:
            await self.send(tab, {"type": "resumed"})
        self.publish("browser.resumed", {"tab_id": tab.tab_id})
        return tab

    async def send(self, tab: TabSession, payload: dict[str, Any]) -> bool:
        ws = tab.ws
        if ws is None:
            return False
        try:
            await ws.send_text(json.dumps(payload))
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------ requests
    def _remember(self, req: BridgeRequest) -> None:
        self.requests[req.request_id] = req
        while len(self.requests) > MAX_FINISHED_REQUESTS:
            oldest_id, oldest = next(iter(self.requests.items()))
            if not oldest.final:
                break
            self.requests.pop(oldest_id)  # only the in-memory copy: the durable record stays

    def get_request(self, request_id: str) -> BridgeRequest:
        req = self.requests.get(request_id)
        if req is None:
            raise HubError("request_not_found", "Unknown request.", 404)
        return req

    # ------------------------------------------------------------------ idempotency
    def _duplicate(self, key: str | None, digest: str) -> BridgeRequest | None:
        """The original request when ``key`` was used before. The same key with another payload is refused."""
        if not key:
            return None
        rec = self.idem.get(key)
        if rec is None:
            return None
        if rec.digest != digest:
            raise HubError(
                "idempotency_key_conflict",
                "This idempotency key was already used for a different request. Nothing was sent.",
                409,
            )
        logger.info("duplicate idempotency key ignored request=%s status=%s", rec.request_id, rec.status)
        return self._from_record(rec)

    def _record_new(self, req: BridgeRequest, digest: str) -> BridgeRequest | None:
        """Write the request down before it is queued. Returns the original if another caller got the key first."""
        created = self.idem.create(
            key=req.idempotency_key,
            request_id=req.request_id,
            kind=req.kind,
            digest=digest,
            tab_id=req.tab_id,
            timeout_ms=req.timeout_ms,
        )
        if created is not None:
            return None
        rec = self.idem.get(req.idempotency_key)
        if rec is None:  # pragma: no cover - the key vanished between two reads
            raise HubError("idempotency_unavailable", "The request could not be recorded.", 503)
        if rec.digest != digest:
            raise HubError(
                "idempotency_key_conflict", "This idempotency key was already used for a different request.", 409
            )
        return self._from_record(rec)

    def _from_record(self, rec: Record) -> BridgeRequest:
        """The live request, or one rebuilt from its durable record (after a restart, or once evicted from memory)."""
        live = self.requests.get(rec.request_id)
        if live is not None:
            return live
        req = BridgeRequest(
            request_id=rec.request_id,
            idempotency_key=rec.key,
            tab_id=rec.tab_id,
            kind=cast(Literal["prompt", "command"], rec.kind),
            timeout_ms=rec.timeout_ms,
            status=cast(RequestStatus, rec.status),
            content=rec.content,
            data=rec.data,
            error=rec.error,
            created_at=rec.created_at,
            finished_at=rec.finished_at,
            dispatched=rec.dispatched,
        )
        if req.final:
            req.done.set()
        self.requests[req.request_id] = req
        return req

    def _mark_dispatched(self, req: BridgeRequest) -> None:
        """Written BEFORE the page is told: a crash while sending then leaves 'uncertain', never 'not delivered'."""
        req.dispatched = True
        self.idem.update(req.request_id, status="running", dispatched=True)

    def submit_prompt(
        self, tab_id: str, text: str, idempotency_key: str | None, timeout_ms: int | None
    ) -> tuple[BridgeRequest, bool]:
        digest = payload_digest("prompt", text=text)
        duplicate = self._duplicate(idempotency_key, digest)
        if duplicate is not None:
            return duplicate, True
        tab = self.get_tab(tab_id)
        if not text.strip():
            raise HubError("text_required", "The prompt is empty.", 422)
        if len(text) > MAX_PROMPT_CHARS:
            raise HubError("prompt_too_large", f"Prompts are limited to {MAX_PROMPT_CHARS} characters.", 413)
        req = BridgeRequest(
            request_id=f"req_{uuid.uuid4().hex[:20]}",
            idempotency_key=idempotency_key or uuid.uuid4().hex,
            tab_id=tab.tab_id,
            kind="prompt",
            text=text,
            timeout_ms=timeout_ms or self.settings.default_request_timeout_ms,
        )
        raced = self._record_new(req, digest)
        if raced is not None:
            return raced, True
        self._remember(req)
        tab.queue.append(req)
        tab.record("queued", req.request_id)
        logger.info("prompt queued request=%s tab=%s chars=%d", req.request_id, tab.tab_id, len(text))
        tab.wake.set()
        self.publish_request(req)
        self.publish_tab(tab)
        return req, False

    async def recover_reply(self, tab_id: str, text: str, idempotency_key: str) -> BridgeRequest:
        """Finish an ``uncertain`` prompt with the answer the page shows. The prompt is never submitted again.

        The answer is taken only when the newest question on the page is this prompt and the page has stopped writing.
        """
        rec = self.idem.get(idempotency_key)
        if rec is None or rec.kind != "prompt" or rec.digest != payload_digest("prompt", text=text):
            raise HubError("not_recoverable", "No request with this key and text is on record.", 409)
        req = self._from_record(rec)
        if req.status == "completed":
            return req
        if req.status != "uncertain":
            raise HubError("not_recoverable", f"The request is {req.status}; there is nothing to recover.", 409)
        read, _ = self.submit_command(tab_id, "read_last_reply", {}, None, None)
        await read.done.wait()
        page = read.data or {}
        if read.status != "completed" or not same_question(str(page.get("question") or ""), text):
            raise HubError("reply_not_found", "The page does not show this question as its newest one.", 409)
        if page.get("generating"):
            raise HubError("reply_not_finished", "The page is still writing the answer. Try again when it stops.", 409)
        content = str(page.get("text") or "")[:MAX_RESPONSE_CHARS]
        if not page.get("found") or not content:
            raise HubError("reply_not_found", "The page shows no answer to this question.", 409)
        if not self.idem.complete_uncertain(req.request_id, content):
            raise HubError("not_recoverable", "The request changed meanwhile.", 409)
        req.status, req.content, req.error, req.finished_at = "completed", content, None, _now()
        self.requests[req.request_id] = req
        req.done.set()
        logger.info("reply recovered from the page request=%s chars=%d", req.request_id, len(content))
        self.publish_request(req)
        return req

    def submit_command(
        self, tab_id: str, name: str, args: dict[str, Any], idempotency_key: str | None, timeout_ms: int | None
    ) -> tuple[BridgeRequest, bool]:
        clean = self._validate_command(name, args)
        digest = payload_digest("command", command=name, args=clean)
        duplicate = self._duplicate(idempotency_key, digest)
        if duplicate is not None:
            return duplicate, True
        tab = self.get_tab(tab_id)
        req = BridgeRequest(
            request_id=f"req_{uuid.uuid4().hex[:20]}",
            idempotency_key=idempotency_key or uuid.uuid4().hex,
            tab_id=tab.tab_id,
            kind="command",
            command=name,
            args=clean,
            text=clean.get("text"),
            timeout_ms=timeout_ms or self.settings.default_command_timeout_ms,
        )
        raced = self._record_new(req, digest)
        if raced is not None:
            return raced, True
        self._remember(req)
        tab.record(f"command:{name}", req.request_id)
        if name in QUEUE_BYPASS_COMMANDS:
            if tab.ws is None:
                self._finish(
                    req, "failed", error={"code": ErrorCode.TAB_DISCONNECTED.value, "message": "Tab is not connected."}
                )
                return req, False
            tab.side[req.request_id] = req
            asyncio.get_running_loop().create_task(self._run_side(tab, req))
        else:
            tab.queue.append(req)
            tab.wake.set()
        self.publish_request(req)
        self.publish_tab(tab)
        return req, False

    @staticmethod
    def _validate_command(name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name not in AGENT_COMMANDS:
            raise HubError("unknown_command", "Unsupported command.", 422)
        clean: dict[str, Any] = {}
        if name == "submit":
            text = args.get("text")
            if not isinstance(text, str) or not text.strip():
                raise HubError("text_required", "submit needs a non-empty text.", 422)
            if len(text) > MAX_PROMPT_CHARS:
                raise HubError("prompt_too_large", "Prompt exceeds the limit.", 413)
            clean["text"] = text
        wants_repo = name == "select_repo" or (name in ("submit", "selector_test") and args.get("repo") is not None)
        if wants_repo:
            repo = args.get("repo")
            if not isinstance(repo, str) or not REPO_RE.fullmatch(repo) or ".." in repo:
                raise HubError("invalid_repo", "repo must look like owner/name.", 422)
            clean["repo"] = repo
        if name == "selector_test" and isinstance(args.get("highlight"), bool):
            clean["highlight"] = args["highlight"]
        return clean

    def cancel(self, request_id: str) -> BridgeRequest:
        req = self.get_request(request_id)
        if req.final:
            return req
        tab = self.tabs.get(req.tab_id)
        if tab is not None and req in tab.queue:
            tab.queue.remove(req)
            self._finish(
                req, "cancelled", error={"code": ErrorCode.CANCELLED.value, "message": "Cancelled by the owner."}
            )
            self.publish_tab(tab)
            return req
        if tab is not None and tab.current is req:
            # Ask the page to stop generating; the request ends as cancelled either way.
            if req.kind == "prompt" or req.command == "submit":
                asyncio.get_running_loop().create_task(
                    self.send(
                        tab,
                        CommandOut(
                            request_id=f"stop_{req.request_id}", name="stop", args={}, timeout_ms=5000
                        ).model_dump(),
                    )
                )
            self._finish(
                req, "cancelled", error={"code": ErrorCode.CANCELLED.value, "message": "Cancelled by the owner."}
            )
        return req

    def reorder(self, tab_id: str, request_ids: list[str]) -> TabSession:
        tab = self.get_tab(tab_id)
        current = {r.request_id: r for r in tab.queue}
        if sorted(request_ids) != sorted(current):
            raise HubError("invalid_order", "The new order must list exactly the queued requests.", 422)
        tab.queue = [current[rid] for rid in request_ids]
        tab.record("queue_reordered")
        self.publish_tab(tab)
        return tab

    def _finish(
        self,
        req: BridgeRequest,
        status: RequestStatus,
        *,
        content: str | None = None,
        data: dict[str, Any] | None = None,
        error: dict[str, str] | None = None,
    ) -> None:
        if req.final:
            return
        req.status = status
        if content is not None:
            req.content = content[:MAX_RESPONSE_CHARS]
        if data is not None:
            req.data = data
        req.error = error
        req.finished_at = _now()
        if req.started_at is None:
            req.started_at = req.finished_at
        self.idem.update(
            req.request_id,
            status=status,
            content=req.content,
            data=req.data,
            error=req.error,
            finished=True,
        )
        req.done.set()
        logger.info(
            "request finished request=%s status=%s chars=%d ms=%d error=%s",
            req.request_id,
            status,
            len(req.content),
            req.duration_ms(),
            error["code"] if error else None,
        )
        self.publish_request(req)
        tab = self.tabs.get(req.tab_id)
        if tab is not None:
            tab.wake.set()

    def normalized(self, req: BridgeRequest) -> dict[str, Any]:
        tab = self.tabs.get(req.tab_id)
        connection_id = None
        if tab is not None:
            for conn in self.store.state.connections.values():
                if conn.device_id == tab.device_id and conn.tab_key == tab.tab_key:
                    connection_id = conn.connection_id
        status = req.status if req.status in ("completed", "failed", "cancelled", "uncertain") else "running"
        return {
            "request_id": req.request_id,
            "idempotency_key": req.idempotency_key,
            "connection_id": connection_id,
            "kind": "browser_session",
            "provider_instance": tab.adapter_id if tab else None,
            "status": status,
            "content": req.content,
            "data": req.data,
            "attachments": [],
            "usage": None,
            "error": req.error,
            "duration_ms": req.duration_ms(),
        }

    # ------------------------------------------------------------------ messages from the page
    def on_delta(self, tab: TabSession, request_id: str, offset: int, text: str) -> None:
        req = tab.current
        if req is None or req.request_id != request_id or req.final:
            return
        if offset > len(req.content):
            return  # a gap: wait for the final result, which carries the full text
        req.content = (req.content[:offset] + text)[:MAX_RESPONSE_CHARS]
        self.publish("request.delta", {"request_id": request_id, "tab_id": tab.tab_id, "offset": offset, "text": text})

    def on_result(
        self,
        tab: TabSession,
        request_id: str,
        ok: bool,
        content: str | None,
        data: dict[str, Any] | None,
        error: dict[str, str] | None,
    ) -> None:
        req = tab.side.pop(request_id, None)
        if req is None and tab.current is not None and tab.current.request_id == request_id:
            req = tab.current
        if req is None or req.final:
            return
        if ok:
            self._finish(req, "completed", content=content if content is not None else req.content, data=data)
            if req.command == "selector_test" and data is not None:
                tab.record("selector_test", "passed" if data.get("passed") else "failed")
        else:
            err = error or {"code": ErrorCode.COMMAND_FAILED.value, "message": "The page reported a failure."}
            tab.last_error = f"{err['code']}: {err['message']}"[:200]
            self._finish(req, "failed", error=err)
        self.publish_tab(tab)

    # ------------------------------------------------------------------ workers
    async def _run_side(self, tab: TabSession, req: BridgeRequest) -> None:
        req.status = "running"
        req.started_at = _now()
        self._mark_dispatched(req)
        self.publish_request(req)
        assert req.command is not None
        sent = await self.send(
            tab,
            CommandOut(
                request_id=req.request_id,
                name=cast(AgentCommandName, req.command),
                args=req.args,
                timeout_ms=req.timeout_ms,
            ).model_dump(),
        )
        if not sent:
            tab.side.pop(req.request_id, None)
            self._finish(
                req, "failed", error={"code": ErrorCode.TAB_DISCONNECTED.value, "message": "Tab is not connected."}
            )
            return
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(req.done.wait(), timeout=req.timeout_ms / 1000 + 2)
        if not req.final:
            tab.side.pop(req.request_id, None)
            self._finish(
                req,
                "failed",
                error={"code": ErrorCode.GENERATION_TIMEOUT.value, "message": "The page did not answer in time."},
            )

    def _ready_to_dispatch(self, tab: TabSession) -> bool:
        return tab.ws is not None and not tab.blocked and tab.current is None and bool(tab.queue)

    async def _tab_worker(self, tab: TabSession) -> None:
        while True:
            while not self._ready_to_dispatch(tab):
                tab.wake.clear()
                await tab.wake.wait()
            req = tab.queue.pop(0)
            tab.current = req
            req.status = "running"
            req.started_at = _now()
            self.set_state(tab, TabState.BUSY)
            self.publish_request(req)
            try:
                await self._dispatch(tab, req)
            finally:
                tab.current = None
                if not tab.blocked and tab.ws is not None:
                    self.set_state(tab, TabState.READY)
                self.publish_tab(tab)

    async def _dispatch(self, tab: TabSession, req: BridgeRequest) -> None:
        if req.kind == "prompt":
            out: dict[str, Any] = PromptOut(
                request_id=req.request_id,
                idempotency_key=req.idempotency_key,
                text=req.text or "",
                timeout_ms=req.timeout_ms,
            ).model_dump()
        else:
            assert req.command is not None
            out = CommandOut(
                request_id=req.request_id,
                name=cast(AgentCommandName, req.command),
                args=req.args,
                timeout_ms=req.timeout_ms,
            ).model_dump()
        self._mark_dispatched(req)
        if not await self.send(tab, out):
            self._finish(
                req,
                "uncertain",
                error={"code": ErrorCode.UNCERTAIN_SUBMISSION.value, "message": "Sending to the tab failed."},
            )
            return
        # The timeout clock pauses while the tab waits for a human (the owner may take a while).
        remaining = req.timeout_ms / 1000 + 2
        while not req.final and remaining > 0:
            step = min(0.25, remaining)
            started = time.monotonic()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(req.done.wait(), timeout=step)
            if not tab.blocked:
                remaining -= time.monotonic() - started
        if not req.final:
            await self.send(
                tab, CommandOut(request_id=f"stop_{req.request_id}", name="stop", args={}, timeout_ms=5000).model_dump()
            )
            self._finish(
                req,
                "failed",
                error={"code": ErrorCode.GENERATION_TIMEOUT.value, "message": "No complete answer in time."},
            )

    # ------------------------------------------------------------------ devices
    async def revoke_device(self, device_id: str) -> bool:
        device = self.store.state.devices.pop(device_id, None)
        if device is None:
            return False
        for conn_id in [k for k, c in self.store.state.connections.items() if c.device_id == device_id]:
            self.store.state.connections.pop(conn_id)
        self.store.save()
        for tab in list(self.tabs.values()):
            if tab.device_id == device_id:
                ws = tab.ws
                connection_id = tab.connection_id
                if ws is not None and connection_id is not None:
                    self.on_disconnect(tab, connection_id)
                    with contextlib.suppress(Exception):
                        await ws.close(code=CloseCode.REVOKED, reason="revoked")
                for req in list(tab.queue):
                    self._finish(
                        req, "cancelled", error={"code": ErrorCode.CANCELLED.value, "message": "Device revoked."}
                    )
                tab.queue.clear()
                if tab.worker is not None:
                    tab.worker.cancel()
                self.tabs.pop(tab.tab_id, None)
                self.publish("tab.removed", {"tab_id": tab.tab_id})
        logger.info("device revoked device=%s", device_id)
        self.publish("device.revoked", {"device_id": device_id})
        return True

    def devices_summary(self) -> list[dict[str, Any]]:
        out = []
        for device in sorted(self.store.state.devices.values(), key=lambda d: d.created_at):
            tabs = [t for t in self.tabs.values() if t.device_id == device.device_id]
            out.append(
                {
                    "device_id": device.device_id,
                    "name": device.name,
                    "created_at": device.created_at,
                    "last_seen_at": device.last_seen_at,
                    "connected_tabs": sum(1 for t in tabs if t.ws is not None),
                    "script_versions": sorted({t.script_version for t in tabs if t.script_version}),
                }
            )
        return out

    def adapter_payload(self, adapter_id: str) -> dict[str, Any]:
        adapter = self.adapters.get(adapter_id)
        return dict(adapter.data) if adapter else {}

    async def push_adapter(self, adapter_id: str) -> int:
        """Send an edited adapter to every connected tab that uses it (no userscript rebuild)."""
        count = 0
        for tab in self.tabs.values():
            if (
                tab.adapter_id == adapter_id
                and tab.ws is not None
                and await self.send(tab, {"type": "adapter", "adapter": self.adapter_payload(adapter_id)})
            ):
                count += 1
        self.publish("adapter.updated", {"adapter_id": adapter_id})
        return count

    def is_read_only(self, name: str) -> bool:
        return name in READ_ONLY_COMMANDS
