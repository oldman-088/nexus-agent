"""Authenticated HTTP client for the Local Browser Bridge (loopback only)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any, cast
from urllib.parse import quote, urlparse

import httpx

from app.core.config import Settings


class BridgeUnavailable(Exception):
    """The bridge could not be used. ``maybe_delivered``: the request may nevertheless have reached it (a read
    timeout or a dropped answer after it was sent); only a failure to connect proves that it did not."""

    def __init__(self, message: str = "", *, maybe_delivered: bool = False) -> None:
        super().__init__(message)
        self.maybe_delivered = maybe_delivered


class BridgeClient:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        host = urlparse(settings.bridge_url).hostname
        if host not in ("127.0.0.1", "localhost"):
            raise ValueError("The bridge must be on a loopback address.")
        self._settings = settings
        self._client = client or httpx.AsyncClient(base_url=settings.bridge_url, timeout=httpx.Timeout(10.0, read=None))

    def _token(self) -> str:
        if self._settings.bridge_token:
            return self._settings.bridge_token
        try:
            return (self._settings.bridge_state_dir / "api-token").read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise BridgeUnavailable("The bridge API token is not available. Start the bridge once.") from exc

    def api_token(self) -> str | None:
        """The bridge token for the signed-in owner's browser (a local-only app that cannot read the token file)."""
        try:
            return self._token()
        except BridgeUnavailable:
            return None

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token()}"}

    async def _json(self, method: str, path: str, body: Any = None, wait_s: float | None = None) -> dict[str, Any]:
        try:
            resp = await self._client.request(method, path, headers=self._headers, json=body, timeout=wait_s or 10.0)
        except httpx.HTTPError as exc:
            never_sent = isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))
            raise BridgeUnavailable("The bridge is not reachable.", maybe_delivered=not never_sent) from exc
        data = resp.json() if resp.content else {}
        if resp.status_code >= 400:
            detail = data.get("detail") if isinstance(data, dict) else None
            code = detail.get("code") if isinstance(detail, dict) else "bridge_error"
            raise BridgeError(
                resp.status_code, str(code), str((detail or {}).get("message", "")) if isinstance(detail, dict) else ""
            )
        return cast("dict[str, Any]", data)

    async def healthy(self) -> bool:
        try:
            return (await self._client.get("/health", timeout=3.0)).status_code == 200
        except httpx.HTTPError:
            return False

    async def idempotency(self) -> tuple[bool, str | None]:
        """What the bridge says about its request keys: (durable across its restarts, store epoch).

        An unreachable bridge, an older bridge that does not report it, or one that says it is not persistent all
        give (False, None): the caller must then treat a repeated key as no guarantee at all."""
        try:
            resp = await self._client.get("/health", timeout=3.0)
            data = resp.json() if resp.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            return False, None
        info = data.get("idempotency") if isinstance(data, dict) else None
        if not isinstance(info, dict) or info.get("persistent") is not True or not info.get("epoch"):
            return False, None
        return True, str(info["epoch"])

    async def tabs(self) -> list[dict[str, Any]]:
        return list((await self._json("GET", "/v1/tabs")).get("tabs", []))

    async def tab(self, tab_id: str) -> dict[str, Any]:
        return await self._json("GET", f"/v1/tabs/{tab_id}")

    async def profiles(self) -> list[dict[str, Any]]:
        """Browser profiles the bridge manages, each with the tabs (``tab_ids``) it holds right now."""
        return list((await self._json("GET", "/v1/browser/profiles", wait_s=20.0)).get("profiles", []))

    async def launch_profile(self, profile_id: str, url: str | None) -> dict[str, Any]:
        return await self._json("POST", f"/v1/browser/profiles/{profile_id}/launch", {"url": url}, wait_s=20.0)

    async def adapter(self, adapter_id: str) -> dict[str, Any]:
        return await self._json("GET", f"/v1/adapters/{adapter_id}")

    async def submit(
        self, tab_id: str, text: str, idempotency_key: str, timeout_ms: int | None = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"tab_id": tab_id, "text": text, "idempotency_key": idempotency_key}
        if timeout_ms:
            body["timeout_ms"] = timeout_ms
        return await self._json("POST", "/v1/requests", body)

    async def recover(self, tab_id: str, text: str, idempotency_key: str) -> dict[str, Any]:
        """Ask for the page's answer to an uncertain prompt. The bridge sends nothing to the page."""
        body = {"tab_id": tab_id, "text": text, "idempotency_key": idempotency_key}
        return await self._json("POST", "/v1/requests/recover", body)

    async def command(self, tab_id: str, name: str, args: dict[str, Any], wait: bool = True) -> dict[str, Any]:
        suffix = "?wait=true" if wait else ""
        return await self._json(
            "POST", f"/v1/tabs/{tab_id}/commands{suffix}", {"name": name, "args": args}, wait_s=130.0
        )

    async def get_request(self, request_id: str) -> dict[str, Any]:
        return await self._json("GET", f"/v1/requests/{request_id}")

    async def operation(self, idempotency_key: str) -> dict[str, Any]:
        """The bridge's durable record of one request key. Read only. An older bridge answers 404 (BridgeError)."""
        return await self._json("GET", f"/v1/operations?key={quote(idempotency_key, safe='')}")

    async def cancel(self, request_id: str) -> None:
        try:
            await self._json("POST", f"/v1/requests/{request_id}/cancel")
        except (BridgeError, BridgeUnavailable):
            return

    async def stream(self, request_id: str) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        """Yields ("delta", {offset,text}) and finally ("final", normalized_response)."""
        try:
            async with self._client.stream("GET", f"/v1/requests/{request_id}/stream", headers=self._headers) as resp:
                if resp.status_code >= 400:
                    raise BridgeError(resp.status_code, "stream_failed", "")
                event = ""
                async for line in resp.aiter_lines():
                    if line.startswith("event:"):
                        event = line[6:].strip()
                    elif line.startswith("data:") and event:
                        yield event, json.loads(line[5:].strip())
                        if event == "final":
                            return
        except httpx.HTTPError as exc:
            raise BridgeUnavailable("The bridge connection was lost.") from exc

    async def aclose(self) -> None:
        await self._client.aclose()


class BridgeError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message
