"""Local HTTP API + app WebSockets. Everything except /health and the userscript download needs the API token."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import re
import time
import uuid
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .adapters import AdapterError
from .hub import Hub, HubError
from .liveview import CdpError, CdpSession, LiveEnvelope, SimpleIn, SwitchIn, apply_input
from .profiles import BrowserPool, ProfileError
from .protocol import AGENT_COMMANDS, BRIDGE_VERSION, MAX_PROMPT_CHARS, AttentionOut, CloseCode, RotateOut
from .store import SavedConnection, TermsConfirmation
from .userscript import ARENA_ORIGINS, build_userscript
from .ws_userscript import handle_userscript, normalize_origin


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PromptBody(_Body):
    tab_id: str = Field(max_length=64)
    text: str = Field(max_length=MAX_PROMPT_CHARS)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=128)
    timeout_ms: int | None = Field(default=None, ge=1000, le=3_600_000)


class RecoverBody(_Body):
    tab_id: str = Field(max_length=64)
    text: str = Field(max_length=MAX_PROMPT_CHARS)
    idempotency_key: str = Field(min_length=8, max_length=128)


class CommandBody(_Body):
    name: str = Field(max_length=40)
    args: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=128)
    timeout_ms: int | None = Field(default=None, ge=500, le=3_600_000)


class ReorderBody(_Body):
    request_ids: list[str] = Field(max_length=500)


class AdapterBody(_Body):
    yaml: str = Field(max_length=200_000)


class TermsBody(_Body):
    confirmed: bool


class ConnectionBody(_Body):
    name: str = Field(min_length=1, max_length=80)
    tab_id: str = Field(max_length=64)


class LaunchBody(_Body):
    url: str | None = Field(default=None, max_length=2000)


class ProfileBody(_Body):
    name: str = Field(min_length=1, max_length=40)


class AccountBody(_Body):
    account: str = Field(default="", max_length=120)


class GuardBody(_Body):
    enabled: bool
    url: str = Field(default="", max_length=2000)


def _http(exc: HubError) -> HTTPException:
    return HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": exc.message})


def _check_token(hub: Hub, token: str | None) -> bool:
    return bool(token) and hmac.compare_digest(str(token), hub.api_token)


def build_router(hub: Hub, browser: BrowserPool) -> APIRouter:
    def auth(authorization: str | None = Header(default=None)) -> None:
        token = authorization[7:].strip() if authorization and authorization.startswith("Bearer ") else None
        if not _check_token(hub, token):
            raise HTTPException(
                status_code=401, detail={"code": "unauthorized", "message": "Missing or invalid API token."}
            )

    r = APIRouter(prefix="/v1", dependencies=[Depends(auth)])

    # ---------------------------------------------------------------- diagnostics
    @r.get("/diagnostics")
    async def diagnostics() -> dict[str, Any]:
        return {
            "bridge_version": BRIDGE_VERSION,
            "uptime_s": round(time.time() - hub.started_at, 1),
            "bind": "127.0.0.1",
            "port": hub.settings.port,
            "min_script_version": hub.settings.min_script_version,
            "devices": len(hub.store.state.devices),
            "tabs": len(hub.tabs),
            "connected_tabs": sum(1 for t in hub.tabs.values() if t.ws is not None),
            "requests_in_memory": len(hub.requests),
            "allowed_page_origins": sorted(hub.adapters.allowed_page_origins()),
            "live_view": {
                "configured": browser.configured,
                "reachable": await browser.reachable() if browser.configured else False,
            },
            "app_subscribers": len(hub.subscribers),
        }

    # ---------------------------------------------------------------- pairing & devices
    @r.post("/pairing/code")
    async def create_code() -> dict[str, Any]:
        code = hub.pairing.create_code()
        hub.publish_pairing()
        return {"code": code.code, "expires_at": code.expires_at, "ttl_s": hub.settings.pairing_ttl_s}

    @r.get("/pairing")
    async def pairing_status() -> dict[str, Any]:
        active = hub.pairing.active()
        return {
            "active": active is not None,
            "expires_at": active.expires_at if active else None,
            "waiting_tabs": len(hub.pending_pairing_tabs),
        }

    @r.delete("/pairing/code")
    async def cancel_code() -> dict[str, Any]:
        hub.pairing.cancel()
        hub.publish_pairing()
        return {"active": False}

    @r.get("/devices")
    async def devices() -> dict[str, Any]:
        return {"devices": hub.devices_summary()}

    @r.post("/devices/{device_id}/revoke")
    async def revoke(device_id: str) -> dict[str, Any]:
        if not await hub.revoke_device(device_id):
            raise HTTPException(status_code=404, detail={"code": "device_not_found", "message": "Unknown device."})
        return {"device_id": device_id, "revoked": True}

    @r.post("/devices/{device_id}/rotate")
    async def rotate(device_id: str) -> dict[str, Any]:
        if device_id not in hub.store.state.devices:
            raise HTTPException(status_code=404, detail={"code": "device_not_found", "message": "Unknown device."})
        tabs = [t for t in hub.tabs.values() if t.device_id == device_id and t.ws is not None]
        if not tabs:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "device_offline",
                    "message": "Open a connected tab of this browser to rotate its credential.",
                },
            )
        credential = hub.pairing.rotate(device_id)
        delivered = 0
        for tab in tabs:  # every tab of the device shares the Tampermonkey storage; one delivery is enough
            if await hub.send(tab, RotateOut(device_id=device_id, credential=credential).model_dump()):
                delivered += 1
                break
        return {"device_id": device_id, "rotated": True, "delivered": delivered > 0}

    # ---------------------------------------------------------------- tabs
    @r.get("/tabs")
    async def tabs() -> dict[str, Any]:
        return {"tabs": [t.summary() for t in hub.tabs.values()]}

    @r.get("/tabs/{tab_id}")
    async def tab(tab_id: str) -> dict[str, Any]:
        try:
            t = hub.get_tab(tab_id)
        except HubError as exc:
            raise _http(exc) from exc
        data = t.summary(events=True)
        data["queued_requests"] = [r.summary() for r in t.queue]
        data["current_request"] = t.current.summary() if t.current else None
        return data

    @r.post("/tabs/{tab_id}/resume")
    async def resume(tab_id: str) -> dict[str, Any]:
        try:
            return (await hub.resume(tab_id)).summary()
        except HubError as exc:
            raise _http(exc) from exc

    @r.post("/tabs/{tab_id}/queue/reorder")
    async def reorder(tab_id: str, body: ReorderBody) -> dict[str, Any]:
        try:
            return hub.reorder(tab_id, body.request_ids).summary()
        except HubError as exc:
            raise _http(exc) from exc

    @r.post("/tabs/{tab_id}/commands", status_code=202)
    async def command(tab_id: str, body: CommandBody, wait: bool = False) -> dict[str, Any]:
        if body.name not in AGENT_COMMANDS:
            raise HTTPException(status_code=422, detail={"code": "unknown_command", "message": "Unsupported command."})
        try:
            req, duplicate = hub.submit_command(tab_id, body.name, body.args, body.idempotency_key, body.timeout_ms)
        except HubError as exc:
            raise _http(exc) from exc
        if wait:
            await req.done.wait()
        return {
            "request": req.summary(),
            "duplicate": duplicate,
            "response": hub.normalized(req) if req.final else None,
        }

    @r.post("/tabs/{tab_id}/focus")
    async def focus(tab_id: str) -> dict[str, Any]:
        try:
            t = hub.get_tab(tab_id)
        except HubError as exc:
            raise _http(exc) from exc
        if browser.configured:
            with contextlib.suppress(Exception):
                target = await browser.find_target(t.origin, t.tab_key)
                if target is not None:
                    await browser.activate(str(target["id"]))
                    return {"method": "cdp"}
        if await hub.send(t, AttentionOut().model_dump()):
            return {"method": "attention"}
        raise HTTPException(status_code=409, detail={"code": "tab_offline", "message": "The tab is not connected."})

    # ---------------------------------------------------------------- requests
    @r.post("/requests/recover")
    async def recover(body: RecoverBody) -> dict[str, Any]:
        try:
            req = await hub.recover_reply(body.tab_id, body.text, body.idempotency_key)
        except HubError as exc:
            raise _http(exc) from exc
        return {"request": req.summary(), "response": hub.normalized(req)}

    @r.post("/requests", status_code=202)
    async def send_prompt(body: PromptBody, wait: bool = False) -> dict[str, Any]:
        try:
            req, duplicate = hub.submit_prompt(body.tab_id, body.text, body.idempotency_key, body.timeout_ms)
        except HubError as exc:
            raise _http(exc) from exc
        if wait:
            await req.done.wait()
        return {
            "request": req.summary(),
            "duplicate": duplicate,
            "response": hub.normalized(req) if req.final else None,
        }

    @r.get("/requests")
    async def list_requests(status: str | None = None, limit: int = 50) -> dict[str, Any]:
        items = [req for req in reversed(hub.requests.values()) if status is None or req.status == status]
        return {"requests": [req.summary() for req in items[: max(1, min(limit, 200))]]}

    @r.get("/operations")
    async def operation_by_key(key: str) -> dict[str, Any]:
        """What became of the request sent under this idempotency key. Reads the durable record only: nothing is
        queued, sent or changed, so it is safe to ask about a request whose delivery is in doubt."""
        rec = hub.idem.get(key)
        if rec is None:
            return {"found": False, "epoch": hub.idem.epoch}
        return {
            "found": True,
            "epoch": hub.idem.epoch,
            "status": rec.status,
            "dispatched": rec.dispatched,
            "content": rec.content if rec.status == "completed" else "",
            "error": rec.error,
        }

    @r.get("/requests/{request_id}")
    async def get_request(request_id: str) -> dict[str, Any]:
        try:
            req = hub.get_request(request_id)
        except HubError as exc:
            raise _http(exc) from exc
        return {"request": req.summary(), "response": hub.normalized(req)}

    @r.post("/requests/{request_id}/cancel")
    async def cancel(request_id: str) -> dict[str, Any]:
        try:
            req = hub.cancel(request_id)
        except HubError as exc:
            raise _http(exc) from exc
        return {"request": req.summary()}

    @r.get("/requests/{request_id}/stream")
    async def stream(request_id: str) -> StreamingResponse:
        """Server-sent events: ``delta`` while generating, then one ``final`` with the normalized response."""
        try:
            req = hub.get_request(request_id)
        except HubError as exc:
            raise _http(exc) from exc

        async def gen() -> Any:
            queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
            hub.subscribers.add(queue)
            try:
                if req.content:
                    yield _sse("delta", {"offset": 0, "text": req.content})
                while not req.final:
                    try:
                        msg = await asyncio.wait_for(queue.get(), timeout=1.0)
                    except TimeoutError:
                        yield ": keep-alive\n\n"
                        continue
                    if msg["type"] == "request.delta" and msg["payload"]["request_id"] == request_id:
                        yield _sse("delta", {"offset": msg["payload"]["offset"], "text": msg["payload"]["text"]})
                yield _sse("final", hub.normalized(req))
            finally:
                hub.subscribers.discard(queue)

        return StreamingResponse(gen(), media_type="text/event-stream")

    # ---------------------------------------------------------------- adapters
    def _adapter_out(adapter_id: str) -> dict[str, Any]:
        adapter = hub.adapters.get(adapter_id)
        if adapter is None:
            raise HTTPException(status_code=404, detail={"code": "adapter_not_found", "message": "Unknown adapter."})
        terms = hub.store.state.terms.get(adapter.id)
        return {
            "id": adapter.id,
            "name": adapter.data.get("name"),
            "enabled": adapter.enabled,
            "real_provider": adapter.real_provider,
            "origins": adapter.origins,
            "overridden": adapter.overridden,
            "capabilities": adapter.data.get("capabilities"),
            "terms_confirmed_at": terms.confirmed_at if terms else None,
            "terms_origins": terms.origins if terms else [],
            "terms_required": adapter.real_provider,
            "usable": adapter.enabled
            and bool(adapter.origins)
            and all(hub.adapters.terms_ok(adapter, o) for o in adapter.origins),
            "yaml": adapter.yaml_text,
        }

    @r.get("/adapters")
    async def adapters() -> dict[str, Any]:
        return {"adapters": [_adapter_out(a.id) for a in hub.adapters.all()]}

    @r.get("/adapters/{adapter_id}")
    async def adapter(adapter_id: str) -> dict[str, Any]:
        return _adapter_out(adapter_id)

    @r.post("/adapters/validate")
    async def validate(body: AdapterBody) -> dict[str, Any]:
        try:
            data = hub.adapters.parse(body.yaml)
        except AdapterError as exc:
            return {"valid": False, "message": exc.message, "errors": exc.errors}
        return {"valid": True, "id": data["id"], "errors": []}

    @r.put("/adapters/{adapter_id}")
    async def update_adapter(adapter_id: str, body: AdapterBody) -> dict[str, Any]:
        try:
            hub.adapters.update(adapter_id, body.yaml)
        except AdapterError as exc:
            raise HTTPException(
                status_code=422, detail={"code": "invalid_adapter", "message": exc.message, "errors": exc.errors}
            ) from exc
        pushed = await hub.push_adapter(adapter_id)
        return {**_adapter_out(adapter_id), "pushed_to_tabs": pushed}

    @r.delete("/adapters/{adapter_id}/override")
    async def reset_adapter(adapter_id: str) -> dict[str, Any]:
        hub.adapters.reset(adapter_id)
        pushed = await hub.push_adapter(adapter_id)
        return {**_adapter_out(adapter_id), "pushed_to_tabs": pushed}

    @r.post("/adapters/{adapter_id}/terms")
    async def confirm_terms(adapter_id: str, body: TermsBody) -> dict[str, Any]:
        adapter = hub.adapters.get(adapter_id)
        if adapter is None:
            raise HTTPException(status_code=404, detail={"code": "adapter_not_found", "message": "Unknown adapter."})
        if body.confirmed:
            hub.store.state.terms[adapter_id] = TermsConfirmation(
                adapter_id=adapter_id, confirmed_at=time.time(), origins=adapter.origins
            )
        else:
            hub.store.state.terms.pop(adapter_id, None)
        hub.store.save()
        # The app's button says "confirm and enable". Adapters such as arena ship switched off and confirming is the
        # owner's decision to use them, so the switch goes on here; only that line of the file changes.
        if body.confirmed and not adapter.enabled:
            switched, found = re.subn(r"(?m)^enabled:[ \t]*false\b", "enabled: true", adapter.yaml_text, count=1)
            if found:
                hub.adapters.update(adapter_id, switched)
                await hub.push_adapter(adapter_id)
        hub.publish("adapter.updated", {"adapter_id": adapter_id})
        return _adapter_out(adapter_id)

    # ---------------------------------------------------------------- saved connections
    @r.get("/connections")
    async def connections() -> dict[str, Any]:
        out = []
        for conn in hub.store.state.connections.values():
            tab_id = hub.tab_id_for(conn.device_id, conn.tab_key)
            t = hub.tabs.get(tab_id)
            out.append({**conn.__dict__, "tab_id": tab_id, "state": t.state.value if t else "DISCONNECTED"})
        return {"connections": out}

    @r.post("/connections", status_code=201)
    async def save_connection(body: ConnectionBody) -> dict[str, Any]:
        try:
            t = hub.get_tab(body.tab_id)
        except HubError as exc:
            raise _http(exc) from exc
        conn = SavedConnection(
            connection_id=f"conn_{uuid.uuid4().hex[:16]}",
            name=body.name.strip(),
            device_id=t.device_id,
            tab_key=t.tab_key,
            adapter_id=t.adapter_id,
            created_at=time.time(),
        )
        hub.store.state.connections[conn.connection_id] = conn
        hub.store.save()
        hub.publish("connection.updated", {"connection_id": conn.connection_id})
        return {**conn.__dict__, "tab_id": t.tab_id, "state": t.state.value}

    @r.delete("/connections/{connection_id}")
    async def delete_connection(connection_id: str) -> dict[str, Any]:
        removed = hub.store.state.connections.pop(connection_id, None) is not None
        hub.store.save()
        hub.publish("connection.updated", {"connection_id": connection_id})
        return {"removed": removed}

    # ---------------------------------------------------------------- managed browser
    @r.post("/browser/launch")
    async def launch(body: LaunchBody) -> dict[str, Any]:
        if body.url is not None:
            origin = normalize_origin(body.url)
            if origin is None:
                raise HTTPException(status_code=422, detail={"code": "invalid_url", "message": "Only http(s) URLs."})
        return await browser.launch(body.url)

    # ---------------------------------------------------------------- browser profiles (one Chrome per profile)
    def _profile_http(exc: ProfileError) -> HTTPException:
        return HTTPException(status_code=exc.status, detail={"code": exc.code, "message": exc.message})

    @r.get("/browser/profiles")
    async def list_profiles() -> dict[str, Any]:
        origins = {t.origin for t in hub.tabs.values()} | hub.adapters.allowed_page_origins()
        profiles = await browser.status(origins)
        by_key: dict[str, str] = {}
        for t in hub.tabs.values():
            by_key[t.tab_key] = t.tab_id
        for p in profiles:
            keys = p.pop("tab_keys")
            p["tab_ids"] = [by_key[k] for k in keys if k in by_key]
        return {"profiles": profiles, "chrome_found": browser.default.find_chrome() is not None}

    @r.post("/browser/profiles", status_code=201)
    async def create_profile(body: ProfileBody) -> dict[str, Any]:
        try:
            rec = browser.create(body.name)
        except ProfileError as exc:
            raise _profile_http(exc) from exc
        hub.publish("browser.profile.created", {"profile_id": rec.id})
        return {"id": rec.id, "name": rec.name, "port": rec.port}

    @r.put("/browser/profiles/{profile_id}")
    async def rename_profile(profile_id: str, body: ProfileBody) -> dict[str, Any]:
        try:
            rec = browser.rename(profile_id, body.name)
        except ProfileError as exc:
            raise _profile_http(exc) from exc
        return {"id": rec.id, "name": rec.name, "port": rec.port}

    @r.delete("/browser/profiles/{profile_id}")
    async def delete_profile(profile_id: str) -> dict[str, Any]:
        try:
            removed = browser.remove(profile_id)
        except ProfileError as exc:
            raise _profile_http(exc) from exc
        hub.publish("browser.profile.removed", {"profile_id": profile_id})
        return {"removed": removed}

    @r.put("/browser/profiles/{profile_id}/account")
    async def set_profile_account(profile_id: str, body: AccountBody) -> dict[str, Any]:
        try:
            return {"account": browser.set_account(profile_id, body.account)}
        except ProfileError as exc:
            raise _profile_http(exc) from exc

    @r.put("/browser/profiles/{profile_id}/guard")
    async def set_profile_guard(profile_id: str, body: GuardBody) -> dict[str, Any]:
        try:
            cfg = browser.set_guard(profile_id, body.enabled, body.url)
        except ProfileError as exc:
            raise _profile_http(exc) from exc
        return {"enabled": cfg.enabled, "url": cfg.url}

    @r.post("/browser/profiles/{profile_id}/launch")
    async def launch_profile(profile_id: str, body: LaunchBody) -> dict[str, Any]:
        if body.url is not None and normalize_origin(body.url) is None:
            raise HTTPException(status_code=422, detail={"code": "invalid_url", "message": "Only http(s) URLs."})
        try:
            return await browser.launch_profile(profile_id, body.url)
        except ProfileError as exc:
            raise _profile_http(exc) from exc

    @r.post("/browser/profiles/{profile_id}/close")
    async def close_profile(profile_id: str) -> dict[str, Any]:
        try:
            return await browser.close_profile(profile_id)
        except ProfileError as exc:
            raise _profile_http(exc) from exc

    return r


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def _app_ws_auth(hub: Hub, ws: WebSocket) -> bool:
    """App sockets: the Origin must be an allowed app origin and the first message must carry the API token."""
    origin = ws.headers.get("origin")
    await ws.accept()
    if origin is not None and origin.rstrip("/") not in hub.settings.app_origins:
        await ws.close(code=int(CloseCode.ORIGIN_REFUSED), reason="origin refused")
        return False
    try:
        first = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=5))
    except (TimeoutError, ValueError, WebSocketDisconnect):
        with contextlib.suppress(Exception):
            await ws.close(code=int(CloseCode.BAD_MESSAGE))
        return False
    if not isinstance(first, dict) or first.get("type") != "auth" or not _check_token(hub, first.get("token")):
        await ws.close(code=int(CloseCode.BAD_CREDENTIAL), reason="bad token")
        return False
    return True


def register_routes(app: FastAPI, hub: Hub, browser: BrowserPool) -> None:
    app.include_router(build_router(hub, browser))

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "nexus-bridge",
            "version": BRIDGE_VERSION,
            # What a client may rely on: request keys survive a restart of this process (SQLite), and `epoch`
            # changes only if that record store is lost, in which case earlier keys can no longer be recognised.
            "idempotency": {"persistent": True, "epoch": hub.idem.epoch, "counts": hub.idem.counts()},
        }

    @app.get("/userscript/nexus.user.js", response_class=PlainTextResponse)
    async def userscript(request: Request) -> PlainTextResponse:
        """The userscript with @match generated from the currently usable adapters. It contains no secret."""
        try:
            text = build_userscript(hub, f"http://127.0.0.1:{hub.settings.port}")
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "not_built",
                    "message": "Build the userscript first (npm run build -w integrations/userscript).",
                },
            ) from exc
        return PlainTextResponse(text, media_type="text/javascript; charset=utf-8")

    @app.get("/userscript/arena.user.js", response_class=PlainTextResponse)
    async def userscript_arena() -> PlainTextResponse:
        """The same connector, matched to https://arena.ai only. The Arena adapter must still be enabled in the app."""
        try:
            text = build_userscript(
                hub,
                f"http://127.0.0.1:{hub.settings.port}",
                origins=ARENA_ORIGINS,
                name="NEXUS Arena Connector",
                path="arena.user.js",
            )
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=503,
                detail={"code": "not_built", "message": "Build the userscript first."},
            ) from exc
        return PlainTextResponse(text, media_type="text/javascript; charset=utf-8")

    @app.websocket("/v1/userscript")
    async def userscript_socket(ws: WebSocket) -> None:
        await handle_userscript(hub, ws)

    @app.websocket("/v1/app/events")
    async def app_events(ws: WebSocket) -> None:
        if not await _app_ws_auth(hub, ws):
            return
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        hub.subscribers.add(queue)
        try:
            await ws.send_text(
                json.dumps({"type": "hello", "ts": time.time(), "payload": {"bridge_version": BRIDGE_VERSION}})
            )
            while True:
                msg = await queue.get()
                await ws.send_text(json.dumps(msg))
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            hub.subscribers.discard(queue)

    @app.websocket("/v1/tabs/{tab_id}/live")
    async def live(ws: WebSocket, tab_id: str) -> None:
        if not await _app_ws_auth(hub, ws):
            return
        await _live_session(hub, browser, ws, tab_id)


async def _live_session(hub: Hub, browser: BrowserPool, ws: WebSocket, tab_id: str) -> None:
    tab = hub.tabs.get(tab_id)
    if tab is None:
        await ws.send_text(json.dumps({"type": "unavailable", "reason": "tab_not_found"}))
        await ws.close()
        return
    if not browser.configured or not await browser.reachable():
        await ws.send_text(json.dumps({"type": "unavailable", "reason": "no_managed_browser"}))
        await ws.close()
        return
    target = await browser.find_target(tab.origin, tab.tab_key)
    if target is None:
        await ws.send_text(json.dumps({"type": "unavailable", "reason": "tab_not_in_managed_browser"}))
        await ws.close()
        return
    while target is not None:
        target = await _stream_target(hub, browser, ws, target)


async def _stream_target(
    hub: Hub, browser: BrowserPool, ws: WebSocket, target: dict[str, Any]
) -> dict[str, Any] | None:
    """Stream one target. Returns another target when the owner switches tabs, else None."""
    session = CdpSession(str(target["webSocketDebuggerUrl"]))
    try:
        await session.open()
        await session.call("Page.enable")
        await session.call(
            "Page.startScreencast", {"format": "jpeg", "quality": 60, "maxWidth": 1280, "maxHeight": 900}
        )
    except (CdpError, OSError, TimeoutError):
        await ws.send_text(json.dumps({"type": "unavailable", "reason": "cdp_failed"}))
        await session.close()
        return None
    await ws.send_text(
        json.dumps(
            {"type": "tab_info", "target_id": target["id"], "url": target.get("url"), "title": target.get("title")}
        )
    )
    switch_to: dict[str, Any] | None = None

    async def pump_frames() -> None:
        while True:
            event = await session.events.get()
            method = event.get("method")
            if method == "_closed":
                return
            params = event.get("params") or {}
            if method == "Page.screencastFrame":
                meta = params.get("metadata") or {}
                await ws.send_text(
                    json.dumps(
                        {
                            "type": "frame",
                            "data": params.get("data"),
                            "width": meta.get("deviceWidth"),
                            "height": meta.get("deviceHeight"),
                        }
                    )
                )
                with contextlib.suppress(CdpError, TimeoutError):
                    await session.call("Page.screencastFrameAck", {"sessionId": params.get("sessionId")}, wait_s=3)
            elif method == "Page.frameNavigated" and not (params.get("frame") or {}).get("parentId"):
                frame = params.get("frame") or {}
                await ws.send_text(
                    json.dumps({"type": "tab_info", "target_id": target["id"], "url": frame.get("url"), "title": None})
                )

    async def read_inputs() -> None:
        nonlocal switch_to
        while True:
            raw = await ws.receive_text()
            try:
                msg = LiveEnvelope.model_validate({"msg": json.loads(raw)}).msg
            except (ValueError, ValidationError):
                await ws.send_text(json.dumps({"type": "error", "message": "invalid input"}))
                continue
            if isinstance(msg, SimpleIn) and msg.type == "activate":
                await browser.activate(str(target["id"]))
            elif isinstance(msg, SimpleIn) and msg.type == "list_tabs":
                tabs = [
                    {"target_id": t["id"], "url": t.get("url"), "title": t.get("title")}
                    for t in await browser.targets()
                ]
                await ws.send_text(json.dumps({"type": "tabs", "tabs": tabs}))
            elif isinstance(msg, SwitchIn):
                for t in await browser.targets():
                    if t["id"] == msg.target_id:
                        switch_to = t
                        return
            else:
                try:
                    reply = await apply_input(session, msg)
                except (CdpError, TimeoutError) as exc:
                    reply = {"type": "error", "message": str(exc)[:200]}
                if reply:
                    await ws.send_text(json.dumps(reply))

    tasks = [asyncio.create_task(pump_frames()), asyncio.create_task(read_inputs())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        for task in tasks:
            task.cancel()
        with contextlib.suppress(Exception):
            await session.call("Page.stopScreencast", wait_s=2)
        await session.close()
    if switch_to is None:
        with contextlib.suppress(Exception):
            await ws.close()
    return switch_to
