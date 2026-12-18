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
    OperationStatus,
    StateHint,
    Support,
    collect,
    flatten_messages,
)
from .bridge_client import BridgeClient, BridgeError, BridgeUnavailable

_BLOCKED = {"WAITING_FOR_USER", "RATE_LIMITED", "SESSION_EXPIRED"}
_POLL_S = 1.0
PROFILE_WAIT_S = 90.0  # how long to wait for an opened profile to show its tab
NEW_CHAT_WAIT_S = 20.0
BUSY_RETRY_WAIT_S = 20.0  # a page that still shows its last answer as running is given this long, once
# For prompts that are complete in themselves. A page in agent mode would otherwise look for the files in its own
# workspace and put up a question box, and no reply ever arrives.
TEXT_ONLY = (
    "Answer now, as text in this chat. Do not run tools or commands, do not look for files in your workspace and do "
    "not open a question box: everything you need is in this message."
)
_SUPPORT_VALUES = ("supported", "partial", "unsupported", "not_verified")


def _support(value: Any) -> Support:
    return cast("Support", value) if value in _SUPPORT_VALUES else "not_verified"


# The user's own instructions for this chat. Labelled "System" the page's model calls them a prompt injection.
_INSTRUCTIONS_LABEL = "My instructions for this conversation (I am the user and I wrote them; please follow them)"


class BrowserSessionConnection:
    kind: ConnectionKind = "browser_session"
    # Nothing is assumed: a resend with the same key is only safe while the bridge keeps its request keys durably,
    # and the bridge has to say so (see ``guarantee``). Until then this connection counts as unsafe.
    delivery = "unsafe"
    # A chat page often answers in plain prose and ignores the FINAL: marker; that reply is the answer.
    plain_reply_is_final = True

    def __init__(
        self,
        id: str,
        bridge: BridgeClient,
        tab_id: str,
        adapter_id: str,
        on_state: StateHint | None = None,
        profile_id: str | None = None,
    ) -> None:
        self.id = id
        self.bridge = bridge
        self.tab_id = tab_id
        self.adapter_id = adapter_id
        self.on_state = on_state
        self.profile_id = profile_id

    @property
    def slot_key(self) -> str:
        return f"profile:{self.profile_id}" if self.profile_id else self.id

    # ---- the profile this connection lives in
    async def _find_profile_tab(self) -> str | None:
        """A connected tab of this connection's adapter inside its profile, if there is one."""
        for profile in await self.bridge.profiles():
            if profile.get("id") != self.profile_id:
                continue
            for tab_id in profile.get("tab_ids") or []:
                tab = await self.bridge.tab(str(tab_id))
                if tab.get("connected") and tab.get("adapter_id") == self.adapter_id:
                    return str(tab_id)
        return None

    async def ensure_tab(self, *, launch: bool) -> None:
        """Makes ``self.tab_id`` point at a live tab. With a profile, a closed browser is opened for the owner.

        The owner signs in once in the profile (the browser keeps the session and saved passwords); NEXUS only opens it.
        A tab that has to be paired or signed in by hand pauses the run (USER_ACTION_REQUIRED) instead of failing it.
        """
        if self.profile_id is None:
            # No profile: the saved tab id goes stale when the page is reloaded or the bridge restarts.
            # Fall back to a connected tab of the same adapter instead of failing with TAB_NOT_FOUND.
            try:
                with contextlib.suppress(BridgeError):
                    if (await self.bridge.tab(self.tab_id)).get("connected"):
                        return
                live = [
                    t for t in await self.bridge.tabs() if t.get("connected") and t.get("adapter_id") == self.adapter_id
                ]
            except (BridgeUnavailable, BridgeError):
                return
            if len(live) > 1:
                # Several browsers show the same page (e.g. the owner's own Chrome too): prefer the tab inside a
                # browser profile NEXUS manages (it runs with the no-throttling flags and is the one it opens).
                with contextlib.suppress(BridgeUnavailable, BridgeError):
                    managed = {str(t) for p in await self.bridge.profiles() for t in p.get("tab_ids") or []}
                    live = [t for t in live if str(t["tab_id"]) in managed]
            if len(live) == 1:
                self.tab_id = str(live[0]["tab_id"])
            return
        try:
            with contextlib.suppress(BridgeError):
                if (await self.bridge.tab(self.tab_id)).get("connected"):
                    return
            found = await self._find_profile_tab()
            if found is None and launch:
                adapter = await self.bridge.adapter(self.adapter_id)
                origins = adapter.get("origins") or []
                start = str(origins[0]) if origins else None
                if start and self.adapter_id == "arena":
                    start = start.rstrip("/") + "/agent"  # Arena's agent page, not its landing page
                await self.bridge.launch_profile(self.profile_id, start)
                waited = 0.0
                while found is None and waited < PROFILE_WAIT_S:
                    await asyncio.sleep(_POLL_S)
                    waited += _POLL_S
                    found = await self._find_profile_tab()
        except BridgeUnavailable as exc:
            raise ConnectionFailure(
                "bridge_unavailable", "The browser bridge is not reachable.", retryable=True
            ) from exc
        except BridgeError as exc:
            raise ConnectionFailure(exc.code.upper(), exc.message or "The bridge refused the request.") from exc
        if found is None:
            raise ConnectionFailure(
                "USER_ACTION_REQUIRED",
                "The browser profile is open but its tab is not connected yet: sign in, pair the tab, then resume.",
            )
        self.tab_id = found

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

    async def guarantee(self) -> tuple[str, str | None]:
        """(``provider`` | ``none``, the bridge's store epoch). ``provider``: the bridge recognises a repeated key
        even after it restarted, so the same key can safely be sent again after an uncertain delivery."""
        persistent, epoch = await self.bridge.idempotency()
        return ("provider", epoch) if persistent else ("none", None)

    async def lookup(self, key: str) -> OperationStatus:
        """What became of the request sent under ``key``. Asks the bridge's record; never sends anything."""
        try:
            data = await self.bridge.operation(key)
        except BridgeUnavailable:
            return OperationStatus("unreachable", detail="The browser bridge is not reachable.")
        except BridgeError as exc:
            if exc.status == 404:
                return OperationStatus("unsupported", detail="This bridge cannot look a request up by its key.")
            return OperationStatus("unreachable", detail=exc.message or exc.code)
        epoch = str(data["epoch"]) if data.get("epoch") else None
        if not data.get("found"):
            return OperationStatus("absent", epoch=epoch)
        status = str(data.get("status"))
        error = data.get("error") or {}
        detail = str(error.get("message") or error.get("code") or "")
        if status == "completed":
            return OperationStatus("completed", str(data.get("content") or ""), epoch=epoch)
        if status in ("queued", "running"):
            return OperationStatus("pending", epoch=epoch)
        # failed: the page reported it. cancelled before dispatch: it never reached the page. A request cancelled
        # after the page had it may well have been carried out, so that stays unknown.
        if (status == "failed" and error.get("code") != "UNCERTAIN_SUBMISSION") or (
            status == "cancelled" and not data.get("dispatched")
        ):
            return OperationStatus("failed", detail=detail, epoch=epoch)
        return OperationStatus("unknown", detail=detail, epoch=epoch)

    async def health(self) -> ConnectionHealth:
        with contextlib.suppress(ConnectionFailure):
            await self.ensure_tab(launch=False)  # never opens a browser just to look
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
        prompt = flatten_messages(request.messages, system_label=_INSTRUCTIONS_LABEL)
        if request.new_conversation:
            prompt = f"{prompt}\n\n{TEXT_ONLY}"
        if len(prompt) > caps.max_prompt_chars:
            raise ConnectionFailure("prompt_too_large", "The prompt is longer than this connection accepts.")
        await self.ensure_tab(launch=True)
        key = request.idempotency_key or f"nx-{uuid.uuid4().hex}"
        if request.recover:
            yield GenerationChunk(result=await self._recover(prompt, key))
            return
        # A key the bridge already knows is answered from its record: leave the page as it is, the answer on it may
        # still be wanted. Only a prompt that is really going to be typed gets an empty conversation first.
        if request.new_conversation and (await self.lookup(key)).state in ("absent", "unsupported"):
            await self._fresh_conversation(request.timeout_s)
        for attempt in (1, 2):
            try:
                async for chunk in self._send_once(request, prompt, key):
                    yield chunk
                return
            except ConnectionFailure as exc:
                # The page itself refused, before typing anything, because its last answer still shows as running.
                # Nothing was sent, so one more try after a wait is safe, under its own key (the refused one is settled).
                if attempt == 2 or exc.code != "SEND_FAILED" or "still busy" not in exc.message:
                    raise
                await asyncio.sleep(BUSY_RETRY_WAIT_S)
                key = f"{key}:again"

    async def _send_once(self, request: GenerationRequest, prompt: str, key: str) -> AsyncIterator[GenerationChunk]:
        try:
            sent = await self.bridge.submit(self.tab_id, prompt, key, int(request.timeout_s * 1000))
        except BridgeUnavailable as exc:
            # Only a failed connection proves nothing was sent. A timeout or a dropped answer may come after the
            # bridge queued the prompt, so that is an uncertain delivery (resent only under the same key).
            raise ConnectionFailure(
                "bridge_unavailable",
                "The browser bridge is not reachable.",
                retryable=True,
                uncertain=exc.maybe_delivered,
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

    async def _page_is_empty(self) -> bool:
        """True when the page shows no question and no reply. Read only."""
        seen = await self.command(AgentCommand(name="read_last_reply"))
        if not seen.ok or seen.data is None:
            raise self._no_new_chat(seen.error, "the page could not be read")
        return not seen.data.get("found") and not seen.data.get("question")

    async def _wait_for_owner(self, limit_s: float) -> None:
        """A page that needs a person (captcha, sign-in, daily limit) is left alone until they have dealt with it."""
        waited, told = 0.0, False
        while True:
            try:
                tab = await self.bridge.tab(self.tab_id)
            except (BridgeUnavailable, BridgeError):
                return  # the send that follows reports what is wrong
            state = str(tab.get("state"))
            if state not in _BLOCKED:
                if told and self.on_state:
                    await self.on_state("resumed", None)
                return
            if not told and self.on_state:
                await self.on_state("waiting_for_user", tab.get("waiting_reason") or state)
            told = True
            if waited >= limit_s:
                raise ConnectionFailure("USER_ACTION_REQUIRED", f"The page needs the owner first ({state}).")
            await asyncio.sleep(_POLL_S)
            waited += _POLL_S

    def _no_new_chat(self, error: dict[str, str] | None, why: str) -> ConnectionFailure:
        code = (error or {}).get("code", "")
        if code == "USER_ACTION_REQUIRED":
            return ConnectionFailure(code, (error or {}).get("message") or "The page needs the owner first.")
        detail = (error or {}).get("message") or why
        return ConnectionFailure(
            "new_chat_failed", f"A new chat could not be opened ({detail}). Nothing was sent.", retryable=True
        )

    async def _fresh_conversation(self, limit_s: float) -> None:
        await self._wait_for_owner(limit_s)
        if await self._page_is_empty():
            return
        clicked = await self.command(AgentCommand(name="new_session"))
        waited = 0.0
        while True:
            # The page draws the new chat on its own time (and may reload): look until it is really empty.
            try:
                if await self._page_is_empty():
                    return
            except ConnectionFailure as exc:
                if exc.code == "USER_ACTION_REQUIRED" or waited >= NEW_CHAT_WAIT_S:
                    raise
            if waited >= NEW_CHAT_WAIT_S:
                raise self._no_new_chat(clicked.error, "the old conversation is still on the page")
            await asyncio.sleep(_POLL_S)
            waited += _POLL_S

    async def _recover(self, prompt: str, key: str) -> GenerationResult:
        try:
            found = await self.bridge.recover(self.tab_id, prompt, key)
        except BridgeUnavailable as exc:
            raise ConnectionFailure("bridge_unavailable", "The bridge connection was lost.", uncertain=True) from exc
        except BridgeError as exc:  # still unknown: the run waits for the owner again, nothing was sent
            raise ConnectionFailure(exc.code.upper(), exc.message, uncertain=True) from exc
        return self._result(found["response"], "")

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
        uncertain = status == "uncertain" or code == "UNCERTAIN_SUBMISSION"
        raise ConnectionFailure(code, message, uncertain=uncertain, answered=not uncertain)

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
        await self.ensure_tab(launch=True)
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
