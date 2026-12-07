"""WebSocket endpoint for the userscript: origin check, version check, pairing, auth, message loop."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
import uuid
from typing import Any
from urllib.parse import urlparse

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from .hub import Hub, TabSession
from .pairing import PairingError, secret_matches
from .protocol import (
    AgentPageState,
    CloseCode,
    DeltaMsg,
    EventMsg,
    HeartbeatAckOut,
    HeartbeatMsg,
    HelloMsg,
    InboundEnvelope,
    PairedOut,
    PairingRequiredOut,
    PairMsg,
    ResultMsg,
    StateMsg,
    TabState,
    WelcomeOut,
    parse_version,
)

logger = logging.getLogger("nexus.bridge.ws")

CONDITION_STATES = {
    "waiting_for_user": TabState.WAITING_FOR_USER,
    "rate_limited": TabState.RATE_LIMITED,
    "session_expired": TabState.SESSION_EXPIRED,
    "provider_error": TabState.PROVIDER_UNAVAILABLE,
}


def normalize_origin(value: str | None) -> str | None:
    if not value:
        return None
    parsed = urlparse(value.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme}://{parsed.hostname.lower()}{port}"


def parse_inbound(raw: str) -> Any:
    return InboundEnvelope.model_validate({"msg": json.loads(raw)}).msg


async def _close(ws: WebSocket, code: CloseCode, reason: str) -> None:
    with contextlib.suppress(Exception):
        await ws.close(code=int(code), reason=reason)


async def _send(ws: WebSocket, payload: dict[str, Any]) -> None:
    await ws.send_text(json.dumps(payload))


async def handle_userscript(hub: Hub, ws: WebSocket) -> None:
    header_origin = normalize_origin(ws.headers.get("origin"))
    await ws.accept()
    # Cross-site WebSocket hijacking protection: the Origin header must be an allowed provider page.
    if header_origin is None or header_origin not in hub.adapters.allowed_page_origins():
        logger.warning("userscript origin refused origin=%s", header_origin)
        await _close(ws, CloseCode.ORIGIN_REFUSED, "origin refused")
        return
    try:
        hello = await _receive_hello(hub, ws, header_origin)
    except (WebSocketDisconnect, RuntimeError):
        return
    if hello is None:
        return
    tab = await _authenticate(hub, ws, hello, header_origin)
    if tab is None:
        return
    await _message_loop(hub, ws, tab)


async def _receive_hello(hub: Hub, ws: WebSocket, header_origin: str) -> HelloMsg | None:
    """Wait for a valid hello. An unpaired page may pair on this socket first, then sends its hello again."""
    pending_key: str | None = None
    try:
        while True:
            try:
                raw = await asyncio.wait_for(
                    ws.receive_text(), timeout=hub.settings.hello_timeout_s if pending_key is None else 330
                )
                msg = parse_inbound(raw)
            except (TimeoutError, ValueError, ValidationError):
                await _close(ws, CloseCode.BAD_MESSAGE, "bad or missing hello")
                return None
            if isinstance(msg, HelloMsg):
                if parse_version(msg.script_version) < parse_version(hub.settings.min_script_version):
                    await _close(ws, CloseCode.SCRIPT_TOO_OLD, f"userscript {msg.script_version} is too old")
                    return None
                if normalize_origin(msg.page_origin) != header_origin:
                    await _close(ws, CloseCode.ORIGIN_REFUSED, "page origin mismatch")
                    return None
                if msg.device_id and msg.credential:
                    return msg
                pending_key = msg.tab_key
                hub.pending_pairing_tabs[pending_key] = {"origin": header_origin, "since": time.time()}
                hub.publish_pairing()
                await _send(ws, PairingRequiredOut().model_dump())
                continue
            if isinstance(msg, PairMsg) and pending_key is not None:
                try:
                    device, credential = hub.pairing.redeem(msg.code, msg.device_name)
                except PairingError as exc:
                    await _send(ws, {"type": "pair_failed", "reason": exc.reason})
                    hub.publish_pairing()
                    continue
                logger.info("device paired device=%s", device.device_id)
                hub.pending_pairing_tabs.pop(pending_key, None)
                await _send(ws, PairedOut(device_id=device.device_id, credential=credential).model_dump())
                hub.publish("device.updated", {"device_id": device.device_id})
                hub.publish_pairing()
                continue
            await _close(ws, CloseCode.BAD_MESSAGE, "expected hello")
            return None
    finally:
        if pending_key is not None:
            hub.pending_pairing_tabs.pop(pending_key, None)
            hub.publish_pairing()


async def _authenticate(hub: Hub, ws: WebSocket, hello: HelloMsg, header_origin: str) -> TabSession | None:
    assert hello.device_id is not None and hello.credential is not None
    device = hub.store.state.devices.get(hello.device_id)
    if device is None:
        await _close(ws, CloseCode.NOT_REGISTERED, "device not registered")
        return None
    if not secret_matches(hello.credential, device.credential_hash):
        logger.warning("userscript bad credential device=%s", hello.device_id)
        await _close(ws, CloseCode.BAD_CREDENTIAL, "bad credential")
        return None
    adapter = hub.adapters.usable_for_origin(header_origin)
    if adapter is None:
        await _close(ws, CloseCode.ORIGIN_REFUSED, "no enabled adapter for this origin")
        return None

    tab_id = hub.tab_id_for(device.device_id, hello.tab_key)
    tab = hub.tabs.get(tab_id)
    if tab is not None and tab.ws is not None and tab.connection_id is not None:
        old_ws, old_conn = tab.ws, tab.connection_id
        hub.on_disconnect(tab, old_conn)
        await _close(old_ws, CloseCode.REPLACED, "replaced by a newer connection")
    if tab is None:
        tab = TabSession(
            tab_id=tab_id,
            device_id=device.device_id,
            tab_key=hello.tab_key,
            adapter_id=adapter.id,
            origin=header_origin,
        )
        hub.tabs[tab_id] = tab
    tab.adapter_id = adapter.id
    tab.origin = header_origin
    tab.page_url = hello.page_url[:2000]
    tab.page_title = hello.page_title[:300]
    tab.script_version = hello.script_version
    tab.ws = ws
    tab.connection_id = uuid.uuid4().hex
    tab.connected_at = tab.last_seen = time.time()
    device.last_seen_at = tab.connected_at
    hub.store.save()
    tab.record("connected", f"script {hello.script_version}")
    if hello.inflight_request_id:
        # The page reloaded while it was working on a request. If it kept the request (it was accepted) it resumes
        # it; otherwise its submission state is unknown and the request ends as uncertain.
        if not hub.on_reconnect_inflight(tab, hello.inflight_request_id, hello.resuming):
            tab.record("uncertain_submission", hello.inflight_request_id)
            hub.publish("request.uncertain_reported", {"tab_id": tab_id, "request_id": hello.inflight_request_id})
    token = hub.sessions.issue(tab_id)
    await _send(
        ws,
        WelcomeOut(
            tab_id=tab_id,
            session_token=token,
            session_expires_in_ms=hub.settings.session_ttl_s * 1000,
            heartbeat_interval_ms=hub.settings.heartbeat_interval_ms,
            adapter=hub.adapter_payload(adapter.id),
            paused=tab.blocked,
        ).model_dump(),
    )
    if not tab.blocked:
        hub.set_state(tab, TabState.AUTHENTICATED)
        hub.set_state(tab, hub.idle_state(tab))
    else:
        hub.publish_tab(tab)
    hub.publish("browser.connected", {"tab_id": tab_id})
    hub.attach(tab)
    logger.info("userscript connected tab=%s adapter=%s", tab_id, adapter.id)
    return tab


async def _message_loop(hub: Hub, ws: WebSocket, tab: TabSession) -> None:
    connection_id = tab.connection_id
    assert connection_id is not None
    heartbeat_deadline = hub.settings.heartbeat_interval_ms / 1000 * 3
    try:
        while True:
            try:
                raw = await asyncio.wait_for(ws.receive_text(), timeout=heartbeat_deadline)
            except TimeoutError:
                await _close(ws, CloseCode.HEARTBEAT_TIMEOUT, "heartbeat timeout")
                return
            try:
                msg = parse_inbound(raw)
            except (ValueError, ValidationError):
                await _close(ws, CloseCode.BAD_MESSAGE, "invalid message")
                return
            if tab.connection_id != connection_id:
                return  # replaced
            tab.last_seen = time.time()
            if isinstance(msg, HeartbeatMsg):
                if not hub.sessions.check(tab.tab_id, msg.session_token):
                    await _close(ws, CloseCode.BAD_CREDENTIAL, "session token expired")
                    return
                token = hub.sessions.issue(tab.tab_id)
                await _send(
                    ws,
                    HeartbeatAckOut(
                        session_token=token, session_expires_in_ms=hub.settings.session_ttl_s * 1000
                    ).model_dump(),
                )
            elif isinstance(msg, StateMsg):
                _on_state(hub, tab, msg)
            elif isinstance(msg, DeltaMsg):
                hub.on_delta(tab, msg.request_id, msg.offset, msg.text)
            elif isinstance(msg, ResultMsg):
                error = msg.error.model_dump(mode="json") if msg.error else None
                hub.on_result(tab, msg.request_id, msg.ok, msg.content, msg.data, error)
            elif isinstance(msg, EventMsg):
                tab.record(msg.kind, msg.detail)
                hub.publish_tab(tab)
            else:
                await _close(ws, CloseCode.BAD_MESSAGE, "unexpected message")
                return
    except WebSocketDisconnect:
        pass
    except RuntimeError:
        pass
    finally:
        hub.on_disconnect(tab, connection_id)
        hub.publish("browser.disconnected", {"tab_id": tab.tab_id})
        logger.info("userscript disconnected tab=%s", tab.tab_id)


def _on_state(hub: Hub, tab: TabSession, msg: StateMsg) -> None:
    if msg.page_url is not None:
        tab.page_url = msg.page_url
    if msg.page_title is not None:
        tab.page_title = msg.page_title
    if msg.agent_state is not None and msg.agent_state != tab.agent_state:
        tab.agent_state = msg.agent_state
        tab.record(f"agent:{msg.agent_state.value}")
    if msg.condition == "ok":
        if tab.page_ok_since is None:
            tab.page_ok_since = time.monotonic()
        # Only a human Resume (or the profile guard, once the page itself has reported no check) clears a block.
        if tab.state == TabState.PROVIDER_UNAVAILABLE:
            hub.set_state(tab, hub.idle_state(tab))
        else:
            hub.publish_tab(tab)
        return
    tab.page_ok_since = None
    state = CONDITION_STATES[msg.condition]
    if state == TabState.WAITING_FOR_USER:
        tab.agent_state = AgentPageState.NEEDS_HUMAN
        hub.publish("browser.waiting_for_user", {"tab_id": tab.tab_id, "reason": msg.reason})
    elif state == TabState.SESSION_EXPIRED:
        hub.publish("browser.session.expired", {"tab_id": tab.tab_id})
    hub.set_state(tab, state, msg.reason)
