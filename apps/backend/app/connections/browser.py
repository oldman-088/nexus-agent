"""Browser-session connection: talks to the Local Browser Bridge (one in-flight request per tab)."""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import AsyncIterator
from typing import Any, cast

from .base import (
    AgentCommand,
    AgentCommandResult,
    AgentPageState,
    ConnectionCapabilities,
    ConnectionFailure,
    ConnectionHealth,
    ConnectionKind,
    GenerationChunk,
    GenerationRequest,
    GenerationResult,
    StateHint,
    Support,
    collect,
    flatten_messages,
)
from .bridge_client import BridgeClient, BridgeError, BridgeUnavailable

_BLOCKED = {"WAITING_FOR_USER", "RATE_LIMITED", "SESSION_EXPIRED"}
_POLL_S = 1.0
_SUPPORT_VALUES = ("supported", "partial", "unsupported", "not_verified")


def _support(value: Any) -> Support:
    return cast("Support", value) if value in _SUPPORT_VALUES else "not_verified"


class BrowserSessionConnection:
    kind: ConnectionKind = "browser_session"

    def __init__(
        self, id: str, bridge: BridgeClient, tab_id: str, adapter_id: str, on_state: StateHint | None = None
    ) -> None:
        self.id = id
        self.bridge = bridge
        self.tab_id = tab_id
        self.adapter_id = adapter_id
        self.on_state = on_state

    async def capabilities(self) -> ConnectionCapabilities:
        try:
            adapter = await self.bridge.adapter(self.adapter_id)
        except (BridgeUnavailable, BridgeError) as exc:
            raise ConnectionFailure(
                "bridge_unavailable", "The browser bridge is not reachable.", retryable=True
            ) from exc
        caps = adapter.get("capabilities") or {}
        return ConnectionCapabilities(
            streaming=_support(caps.get("streaming")),
            # A chat page has no function-calling API; NEXUS uses its text action protocol instead.
            native_tool_calling="unsupported",
            structured_output=_support(caps.get("structured_output")),
            multimodal_input=_support(caps.get("multimodal_input")),
            usage_reporting="unsupported",  # a web page reports no token counts; none are invented
            agent_mode=_support(caps.get("agent_mode")),
            max_concurrency=1,
            max_prompt_chars=int(caps.get("max_prompt_chars") or 100_000),
        )

    async def health(self) -> ConnectionHealth:
        try:
            tab = await self.bridge.tab(self.tab_id)
        except BridgeUnavailable:
            return ConnectionHealth(state="unavailable", detail="bridge_unreachable")
        except BridgeError:
            return ConnectionHealth(state="unavailable", detail="tab_not_found")
        if not tab.get("connected"):
            return ConnectionHealth(state="unavailable", detail="tab_disconnected")
        state = str(tab.get("state"))
        queue = len(tab.get("queue") or [])
        if state in _BLOCKED:
            return ConnectionHealth(state="waiting_for_user", detail=state, queue=queue)
        if state == "BUSY":
            return ConnectionHealth(state="busy", detail=state, queue=queue)
        if state == "READY":
            return ConnectionHealth(state="ok", detail=state, queue=queue)
        return ConnectionHealth(state="degraded", detail=state, queue=queue)

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        return await collect(self.stream(request))

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        caps = await self.capabilities()
        prompt = flatten_messages(request.messages)
        if len(prompt) > caps.max_prompt_chars:
            raise ConnectionFailure("prompt_too_large", "The prompt is longer than this connection accepts.")
        key = request.idempotency_key or f"nx-{uuid.uuid4().hex}"
        try:
            sent = await self.bridge.submit(self.tab_id, prompt, key, int(request.timeout_s * 1000))
        except BridgeUnavailable as exc:
            raise ConnectionFailure(
                "bridge_unavailable", "The browser bridge is not reachable.", retryable=True
            ) from exc
        except BridgeError as exc:
            raise ConnectionFailure(exc.code.upper(), exc.message or "The bridge refused the request.") from exc
        request_id = str(sent["request"]["request_id"])
        poller = asyncio.create_task(self._watch(request_id)) if self.on_state else None
        done = False
        text = ""
        try:
            async for event, data in self.bridge.stream(request_id):
                if event == "delta":
                    offset = int(data["offset"])
                    chunk = str(data["text"])
                    if offset > len(text):
                        continue  # a gap cannot be applied; the final event carries the full text
                    new = (text[:offset] + chunk)[len(text) :] if offset + len(chunk) > len(text) else ""
                    text = text[:offset] + chunk
                    if new:
                        yield GenerationChunk(text=new)
                elif event == "final":
                    done = True
                    yield GenerationChunk(result=self._result(data, text))
                    return
            raise ConnectionFailure("stream_ended", "The bridge stream ended early.", uncertain=True)
        except BridgeUnavailable as exc:
            raise ConnectionFailure("bridge_unavailable", "The bridge connection was lost.", uncertain=True) from exc
        finally:
            if poller:
                poller.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await poller
            if not done:
                # The consumer stopped (cancel/timeout): stop the page too, so it does not keep generating.
                await asyncio.shield(self.bridge.cancel(request_id))

    def _result(self, final: dict[str, Any], streamed: str) -> GenerationResult:
        status = final.get("status")
        err = final.get("error") or {}
        if status == "completed":
            content = str(final.get("content") or streamed)
            return GenerationResult(
                content=content, usage=None, duration_ms=int(final.get("duration_ms") or 0), model=self.adapter_id
            )
        code = str(err.get("code") or "PROVIDER_ERROR")
        message = str(err.get("message") or "The provider page reported an error.")
        raise ConnectionFailure(code, message, uncertain=status == "uncertain" or code == "UNCERTAIN_SUBMISSION")

    async def _watch(self, request_id: str) -> None:
        """Report queue position and human-needed states while a request waits."""
        assert self.on_state is not None
        last: tuple[str, Any] | None = None
        blocked = False
        while True:
            await asyncio.sleep(_POLL_S)
            try:
                tab = await self.bridge.tab(self.tab_id)
            except (BridgeUnavailable, BridgeError):
                continue
            state = str(tab.get("state"))
            if state in _BLOCKED:
                hint: tuple[str, Any] = ("waiting_for_user", tab.get("waiting_reason") or state)
                blocked = True
            elif blocked:
                hint = ("resumed", None)  # the person handled it, whether or not our request is still queued
                blocked = False
            else:
                queue = [str(q) for q in (tab.get("queue") or [])]
                if request_id not in queue:
                    continue
                hint = ("queued", queue.index(request_id) + 1)
            if hint != last:
                last = hint
                await self.on_state(*hint)

    # ---- AgentModeConnection
    async def command(self, cmd: AgentCommand) -> AgentCommandResult:
        try:
            out = await self.bridge.command(self.tab_id, cmd.name, cmd.args)
        except BridgeUnavailable as exc:
            raise ConnectionFailure(
                "bridge_unavailable", "The browser bridge is not reachable.", retryable=True
            ) from exc
        except BridgeError as exc:
            return AgentCommandResult(ok=False, error={"code": exc.code.upper(), "message": exc.message})
        resp = out.get("response") or {}
        if resp.get("status") == "completed":
            return AgentCommandResult(ok=True, data=resp.get("data"))
        err = resp.get("error") or {}
        return AgentCommandResult(
            ok=False, error={"code": str(err.get("code", "COMMAND_FAILED")), "message": str(err.get("message", ""))}
        )

    async def agent_state(self) -> AgentPageState:
        try:
            tab = await self.bridge.tab(self.tab_id)
        except (BridgeUnavailable, BridgeError):
            return "offline"
        if not tab.get("connected"):
            return "offline"
        return cast("AgentPageState", tab.get("agent_state") or "ready")
