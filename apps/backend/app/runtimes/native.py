"""Native ReAct runtime: plan -> act -> observe, native tool calling when supported, text protocol otherwise."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, cast

from sqlalchemy import select

from app.connections.base import (
    ChatMessage,
    ConnectionFailure,
    GenerationRequest,
    GenerationResult,
    ModelConnection,
    ToolSpec,
)
from app.connections.failover import Builder, FailoverConnection
from app.core.ids import new_id
from app.db.models import Agent, AgentVersion, Conversation, Message, Run
from app.events.store import publish_ephemeral
from app.memory.embeddings import normalise
from app.runtimes import policy
from app.runtimes.adapters import autogen
from app.services import mission_chat

from .base import RunHandle, RunSpec, RunState, RuntimeCapabilities, UnsupportedOperation
from .context import DEFAULT_STATE, RunCtx, RunEnded, RuntimeDeps, tx
from .prompting import fit, system_prompt
from .textproto import MAX_REPAIRS, REPAIR_PROMPT, StreamRouter, parse
from .tooling import run_tool_call

log = logging.getLogger("nexus.runtime")
KEEP_RECENT = 4
SUMMARY_PROMPT = "Summarize this conversation briefly, keeping facts, decisions and open requests.\n\n"

# Connection errors after which the owner can fix something and resume (the run is paused, not failed).
RECOVERABLE = {"SESSION_EXPIRED", "RATE_LIMITED", "USER_ACTION_REQUIRED", "bridge_unavailable", "SELECTOR_NOT_FOUND"}


class NativeReActRuntime:
    name = "native"

    def __init__(self, deps: RuntimeDeps) -> None:
        self.deps = deps
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._cancelled: set[str] = set()

    # ------------------------------------------------------------------ AgentRuntime
    async def capabilities(self) -> RuntimeCapabilities:
        return RuntimeCapabilities(
            cancel=True, pause=False, resume=True, native_tools=True, text_action_protocol=True, checkpoints=True
        )

    async def start(self, run: RunSpec) -> RunHandle:
        task = asyncio.create_task(self._guard(run.run_id, run.organization_id))
        self._tasks[run.run_id] = task
        task.add_done_callback(lambda _t: self._tasks.pop(run.run_id, None))
        return RunHandle(run.run_id, task)

    async def cancel(self, run_id: str) -> None:
        self._cancelled.add(run_id)
        task = self._tasks.get(run_id)
        if task is not None:
            task.cancel()

    async def pause(self, run_id: str) -> None:
        raise UnsupportedOperation("pause")

    async def resume(self, run_id: str, input: dict[str, Any] | None = None) -> None:
        """Mark a paused run as resumed. ``input={"resend": bool, "recover": bool}``; the caller enqueues it after.

        ``recover`` asks a browser session for the answer the page already shows, under the same key: nothing is sent.
        """
        resend = bool((input or {}).get("resend"))
        recover = bool((input or {}).get("recover"))
        async with self.deps.db.session() as s:
            run = await s.get(Run, run_id)
            if run is None or run.status != "paused":
                raise UnsupportedOperation("resume: the run is not paused")
            version = await s.get(AgentVersion, run.agent_version_id)
            if version is not None and version.spec.get("runtime") == "autogen":
                raise UnsupportedOperation("resume: the AutoGen adapter cannot resume a run")
            ctx = self._ctx_from(run, None, None)
            ctx.state = {**DEFAULT_STATE, **(run.state or {})}
            pending = ctx.state.get("pending") or {}
            if recover:
                if not (pending.get("kind") == "model" and pending.get("uncertain") and pending.get("key")):
                    raise UnsupportedOperation("resume: there is no unanswered prompt to recover")
                ctx.state["recover"] = pending["key"]
            elif pending.get("kind") == "model" and pending.get("uncertain") and not resend:
                raise UnsupportedOperation(
                    "resume: the prompt may already have been delivered; confirm to send it again"
                )
            if resend and pending.get("kind") == "model":
                ctx.state["attempt"] = int(ctx.state.get("attempt", 0)) + 1  # a new idempotency key
                ctx.state["pending"] = None
        await tx(self.deps, ctx, status="queued", events=[("run.resumed", {"resend": resend})])

    async def get_state(self, run_id: str) -> RunState:
        async with self.deps.db.session() as s:
            run = await s.get(Run, run_id)
            if run is None:
                raise LookupError(run_id)
            st = run.state or {}
            return RunState(
                run_id=run.id,
                status=cast("Any", run.status),
                step=int(st.get("step", 0)),
                pending=st.get("pending"),
                last_sequence=run.last_sequence,
            )

    # ------------------------------------------------------------------ internals
    def _ctx_from(self, run: Run, spec: dict[str, Any] | None, agent: Agent | None) -> RunCtx:
        return RunCtx(
            run_id=run.id,
            organization_id=run.organization_id,
            agent_id=run.agent_id or "",  # only agent runs reach this runtime
            agent_name=agent.name if agent else "",
            spec=spec or {},
            conversation_id=run.conversation_id,
            user_id=run.created_by,
        )

    async def _guard(self, run_id: str, org: str) -> None:
        ctx: RunCtx | None = None
        try:
            ctx = await self._load(run_id)
            await self._execute(ctx)
        except RunEnded:
            return
        except asyncio.CancelledError:
            if run_id in self._cancelled and ctx is not None:
                self._cancelled.discard(run_id)
                await asyncio.shield(
                    self._end(ctx, "cancelled", [("run.cancelled", {"reason": "cancelled by the owner"})])
                )
                return
            raise  # shutdown: the run stays "running" and is paused by startup recovery
        except Exception:
            log.exception("run crashed", extra={"run_id": run_id})
            if ctx is not None:
                await self._fail(ctx, "INTERNAL_ERROR", "The run stopped because of an internal error.", quiet=True)

    async def _load(self, run_id: str) -> RunCtx:
        async with self.deps.db.session() as s:
            run = await s.get(Run, run_id)
            if run is None:
                raise LookupError(run_id)
            version = await s.get(AgentVersion, run.agent_version_id)
            agent = await s.get(Agent, run.agent_id)
            assert version is not None and agent is not None
            ctx = self._ctx_from(run, dict(version.spec), agent)
            ctx.state = {**DEFAULT_STATE, **(run.state or {})}
            ctx.state["scratch"] = list(ctx.state["scratch"])
            first = run.started_at is None

        async def mark_started(sess: Any) -> None:
            row = await sess.get(Run, run_id)
            if row is not None and row.started_at is None:
                row.started_at = time.time()

        events = (
            [
                ("run.started", {}),
                ("agent.started", {"agent_name": agent.name, "runtime": ctx.spec.get("runtime", self.name)}),
            ]
            if first
            else []
        )
        await tx(self.deps, ctx, status="running", events=events, extra=mark_started)
        return ctx

    async def _end(
        self,
        ctx: RunCtx,
        status: str,
        events: list[tuple[str, dict[str, Any]]],
        *,
        output: str | None = None,
        error: dict[str, Any] | None = None,
    ) -> None:
        await tx(
            self.deps,
            ctx,
            status=status,
            events=events,
            output=output,
            error=error,
            finished=status in ("completed", "failed", "cancelled"),
        )

    async def _fail(self, ctx: RunCtx, code: str, message: str, *, quiet: bool = False) -> None:
        await self._end(
            ctx,
            "failed",
            [("agent.failed", {"code": code, "message": message}), ("run.failed", {"code": code, "message": message})],
            error={"code": code, "message": message},
        )
        if not quiet:
            raise RunEnded

    async def _pause(self, ctx: RunCtx, reason: str) -> None:
        await self._end(ctx, "paused", [("run.paused", {"reason": reason})])
        raise RunEnded

    async def _last_input(self, ctx: RunCtx) -> str:
        async with self.deps.db.session() as s:
            run = await s.get(Run, ctx.run_id)
            return run.input if run else ""

    # ------------------------------------------------------------------ the loop
    async def _execute(self, ctx: RunCtx) -> None:
        d = self.deps
        limits = {"max_steps": 30, "timeout_s": 1800, "max_tool_calls": 30, **dict(ctx.spec.get("limits", {}))}
        tool_specs = [
            ToolSpec(name=t.name, description=t.description, input_schema=t.input_schema)
            for t in d.gateway.all(await d.extra_tools(ctx.organization_id) if d.extra_tools else None)
            if t.name in ctx.spec.get("tools", [])
        ]

        if ctx.state["step"] == 0:
            await self._guardrail(ctx, await self._last_input(ctx), "request")

        async def hint(kind: str, value: Any) -> None:
            # Called by a connection while it waits. Waiting for a person is not counted against the time limit.
            mark = ctx.state.setdefault("_wait_mark", None)
            if kind == "waiting_for_user":
                ctx.state["_wait_mark"] = time.monotonic()
                await tx(
                    d,
                    ctx,
                    save_state=False,
                    events=[
                        ("agent.waiting", {"reason": "waiting_for_user", "position": None}),
                        ("browser.waiting_for_user", {"tab_id": ctx.state.get("tab_id", "-"), "reason": str(value)}),
                    ],
                )
            elif kind == "resumed":
                if mark:
                    ctx.excluded_s += time.monotonic() - mark
                ctx.state["_wait_mark"] = None
                await tx(
                    d, ctx, save_state=False, events=[("browser.resumed", {"tab_id": ctx.state.get("tab_id", "-")})]
                )
            elif kind == "queued":
                await tx(
                    d, ctx, save_state=False, events=[("agent.waiting", {"reason": "queued", "position": int(value)})]
                )

        async with d.db.session() as s:
            run = await s.get(Run, ctx.run_id)
            assert run is not None
            try:
                conn = await d.resolve_connection(s, run, hint)
            except ConnectionFailure as exc:
                await self._fail(ctx, exc.code, exc.message)
                return
        fallback_ids = [str(x) for x in (ctx.spec.get("fallback_connection_ids") or []) if str(x) != run.connection_id]
        # A model call that was interrupted or left in doubt is not offered to a fallback when the run continues.
        interrupted = (ctx.state.get("pending") or {}).get("kind") == "model"
        if fallback_ids and d.resolve_by_id is not None and not interrupted:
            resolve = d.resolve_by_id

            def make(cid: str) -> Builder:
                async def build() -> ModelConnection:
                    async with d.db.session() as fs:
                        fr = await fs.get(Run, ctx.run_id)
                        assert fr is not None
                        return cast("ModelConnection", await resolve(fs, fr, cid, hint))

                return build

            conn = FailoverConnection(conn, [(cid, make(cid)) for cid in fallback_ids])
        ctx.connection_kind = conn.kind
        if ctx.spec.get("runtime") == "autogen":
            await self._autogen(ctx, conn, limits)
            return

        pending = ctx.state.get("pending") or {}
        while True:
            if ctx.run_id in self._cancelled:
                raise asyncio.CancelledError
            stop = self._stop(ctx, limits, pending=bool(pending))
            if stop == "STEP_LIMIT":
                await self._fail(ctx, stop, f"The agent reached its limit of {limits['max_steps']} steps.")
            if stop == "RUN_TIMEOUT":
                await self._fail(ctx, stop, "The run used up its time limit.")

            if pending.get("kind") == "approval":
                # Resumed while an approval was open: finish that tool call first.
                call = pending
                pending = {}
                obs = await run_tool_call(d, ctx, str(call["tool"]), call["input"], str(call["call_id"]))
                self._add_observation(ctx, native=False, name=str(call["tool"]), call_id=str(call["call_id"]), obs=obs)
                await self._checkpoint(ctx)
                continue
            pending = {}

            ctx.state["step"] += 1
            caps = await self._caps(ctx, conn)
            native = caps.native_tool_calling == "supported" and bool(tool_specs)
            text_mode = bool(tool_specs) and not native
            history = await self._history(ctx, conn, caps.max_prompt_chars)
            sys_msg = ChatMessage(role="system", content=system_prompt(ctx.spec, tool_specs, text_mode))
            scratch = [ChatMessage.model_validate(m) for m in ctx.state["scratch"]]

            result, final_text, message_id = await self._model_turn(
                ctx,
                conn,
                [sys_msg, *history, *scratch],
                tool_specs if native else [],
                text_mode,
                float(limits["timeout_s"]),
            )

            if native and result.tool_calls:
                ctx.state["scratch"].append(
                    ChatMessage(role="assistant", content=final_text, tool_calls=result.tool_calls).model_dump()
                )
                for call in result.tool_calls:
                    await self._handle_call(ctx, call.name, call.arguments, call.id, limits, native=True)
                await self._checkpoint(ctx)
                continue
            if text_mode:
                parsed = parse(final_text, plain_is_final=bool(getattr(conn, "plain_reply_is_final", False)))
                repairs = 0
                while parsed.kind == "invalid" and repairs < MAX_REPAIRS:
                    repairs += 1
                    ctx.state["scratch"] += [
                        ChatMessage(role="assistant", content=final_text).model_dump(),
                        ChatMessage(role="user", content=REPAIR_PROMPT.format(problem=parsed.problem)).model_dump(),
                    ]
                    scratch = [ChatMessage.model_validate(m) for m in ctx.state["scratch"]]
                    result, final_text, message_id = await self._model_turn(
                        ctx, conn, [sys_msg, *history, *scratch], [], True, float(limits["timeout_s"]), repair=repairs
                    )
                    parsed = parse(final_text, plain_is_final=bool(getattr(conn, "plain_reply_is_final", False)))
                if parsed.kind == "invalid":
                    await self._fail(
                        ctx, "PROTOCOL_ERROR", "The model did not follow the action protocol after repair attempts."
                    )
                if parsed.kind == "action":
                    ctx.state["scratch"].append(ChatMessage(role="assistant", content=final_text.strip()).model_dump())
                    await self._handle_call(ctx, parsed.tool, parsed.input or {}, None, limits, native=False)
                    await self._checkpoint(ctx)
                    continue
                final_text = parsed.text
            await self._complete(ctx, message_id, final_text)
            return

    # ------------------------------------------------------------------ pieces
    async def _autogen(self, ctx: RunCtx, conn: ModelConnection, limits: dict[str, Any]) -> None:
        """Optional AutoGen runtime: the framework runs in its own process; NEXUS performs every model call."""

        async def model(_agent: str, messages: list[dict[str, str]]) -> str:
            if ctx.state["step"] >= int(limits["max_steps"]):
                await self._fail(ctx, "STEP_LIMIT", f"The agent reached its limit of {limits['max_steps']} steps.")
            if ctx.active_s > float(limits["timeout_s"]):
                await self._fail(ctx, "RUN_TIMEOUT", "The run used up its time limit.")
            ctx.state["step"] += 1
            _result, text, _id = await self._model_turn(
                ctx,
                conn,
                [ChatMessage.model_validate(m) for m in messages],
                [],
                False,
                float(limits["timeout_s"]),
            )
            return text

        async def said(agent: str, content: str) -> None:
            await self._guardrail(ctx, content, "answer")
            payload = {"message_id": new_id("msg"), "content": f"[{agent}] {content}", "final": False}
            await tx(self.deps, ctx, events=[("agent.message", payload)])

        history = await self._history(ctx, conn, 40_000)
        task = "\n\n".join(f"{m.role}: {m.content}" for m in history)
        system = system_prompt(ctx.spec, [], False)
        try:
            answer = await autogen.converse(
                task, system, max_messages=autogen.MAX_MESSAGES, model=model, on_message=said
            )
        except autogen.AdapterError as exc:
            await self._fail(ctx, "ADAPTER_ERROR", str(exc))
            return
        await self._complete(ctx, new_id("msg"), answer)

    async def _caps(self, ctx: RunCtx, conn: ModelConnection) -> Any:
        try:
            return await conn.capabilities()
        except ConnectionFailure as exc:
            await self._connection_failed(ctx, exc)
            raise

    async def _history(self, ctx: RunCtx, conn: ModelConnection, max_chars: int) -> list[ChatMessage]:
        if not ctx.conversation_id:
            async with self.deps.db.session() as s:
                run = await s.get(Run, ctx.run_id)
                return [ChatMessage(role="user", content=run.input if run else "")]
        async with self.deps.db.session() as s:
            rows = (
                await s.execute(
                    select(Message)
                    .where(Message.conversation_id == ctx.conversation_id)
                    .order_by(Message.created_at, Message.id)
                )
            ).scalars()
            msgs = [ChatMessage(role="user" if m.role == "user" else "assistant", content=m.content) for m in rows]
        async with self.deps.db.session() as s:
            note = await mission_chat.active_note(s, ctx.conversation_id)
        if note and msgs and msgs[-1].role == "user":  # the owner may talk to the manager while a mission runs
            msgs[-1] = ChatMessage(role="user", content=msgs[-1].content + "\n\n" + note)
        msgs = await self._summarized(ctx, conn, msgs)
        return fit(msgs, int(max_chars * 0.7))

    async def _summarized(self, ctx: RunCtx, conn: ModelConnection, msgs: list[ChatMessage]) -> list[ChatMessage]:
        """Middleware: replace older messages by a model-written summary once the history grows past the limit."""
        limit = (ctx.spec.get("middleware") or {}).get("summarize_after_chars")
        if not limit or len(msgs) <= KEEP_RECENT or sum(len(m.content) for m in msgs) <= int(limit):
            return msgs
        summary = ctx.state.get("summary")
        if summary is None:
            older = "\n".join(f"{m.role}: {m.content}" for m in msgs[:-KEEP_RECENT])
            request = GenerationRequest(
                messages=[ChatMessage(role="user", content=SUMMARY_PROMPT + older[-60_000:])],
                timeout_s=self.deps.step_timeout_s,
                idempotency_key=f"{ctx.run_id}:summary",
            )
            try:
                summary = (await conn.generate(request)).content[:6000]
            except ConnectionFailure as exc:
                await self._connection_failed(ctx, exc)
                raise
            ctx.state["summary"] = summary
        return [
            ChatMessage(role="user", content="Summary of the earlier conversation:\n" + summary),
            *msgs[-KEEP_RECENT:],
        ]

    async def _guardrail(self, ctx: RunCtx, text: str, where: str) -> None:
        """Middleware: stop the run when a blocked term appears. The term itself is not logged."""
        terms = (ctx.spec.get("middleware") or {}).get("blocked_terms") or []
        folded = normalise(text)
        if any(normalise(term) in folded for term in terms if term.strip()):
            await self._fail(ctx, "GUARDRAIL_BLOCKED", f"A guardrail blocked the {where}: it contains a blocked term.")

    async def _model_turn(
        self,
        ctx: RunCtx,
        conn: ModelConnection,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        text_mode: bool,
        timeout_s: float,
        repair: int = 0,
    ) -> tuple[GenerationResult, str, str]:
        d = self.deps
        message_id = new_id("msg")
        # A repair says something else than the call it repairs, so it is a new request with its own key.
        recover_key = ctx.state.pop("recover", None)
        key = recover_key or (
            f"{ctx.run_id}:{ctx.state['step']}:{ctx.state['attempt']}" + (f":r{repair}" if repair else "")
        )
        if recover_key and conn.kind != "browser_session":
            await self._pause(ctx, "uncertain_submission")
        ctx.state["pending"] = {
            "kind": "model",
            "step": ctx.state["step"],
            "attempt": ctx.state["attempt"],
            "uncertain": conn.kind == "browser_session",
            "key": key,
        }
        await tx(d, ctx)  # checkpoint: a model call is about to leave this process
        remaining = max(5.0, timeout_s - ctx.active_s)
        req = GenerationRequest(
            messages=messages,
            tools=tools,
            timeout_s=min(d.step_timeout_s, remaining),
            idempotency_key=key,
            recover=bool(recover_key),
            model=(ctx.spec.get("model_settings") or {}).get("model"),
            max_tokens=(ctx.spec.get("model_settings") or {}).get("max_tokens"),
        )
        router = StreamRouter()
        offset = 0
        full = ""
        result: GenerationResult | None = None
        started = time.monotonic()
        wait_before = ctx.excluded_s
        try:
            async for chunk in conn.stream(req):
                if chunk.text:
                    full += chunk.text
                    shown = router.feed(chunk.text) if text_mode else chunk.text
                    guarded = bool((ctx.spec.get("middleware") or {}).get("blocked_terms"))
                    if (
                        shown and not guarded and not (tools and not text_mode)
                    ):  # with native tools, text before a call is narration
                        publish_ephemeral(
                            d.bus,
                            organization_id=ctx.organization_id,
                            event_type="agent.stream",
                            payload={"message_id": message_id, "offset": offset, "text": shown},
                            run_id=ctx.run_id,
                            agent_id=ctx.agent_id,
                        )
                        offset += len(shown)
                if chunk.result is not None:
                    result = chunk.result
        except ConnectionFailure as exc:
            ctx.add_active(time.monotonic() - started - (ctx.excluded_s - wait_before))
            await self._connection_failed(ctx, exc)
            raise
        elapsed = time.monotonic() - started
        ctx.add_active(elapsed - (ctx.excluded_s - wait_before))
        result = result or GenerationResult(content=full)
        text = result.content or full
        usable = bool(text.strip() or result.tool_calls)
        ctx.state["pending"] = None
        fallback = getattr(conn, "fallback_used", None)
        ctx.state["answered_by"] = fallback  # None: the run's own (primary) connection
        await tx(
            d,
            ctx,
            events=[
                (
                    "provider.response.received",
                    {
                        "connection_id": fallback or ctx.spec.get("connection_id") or "-",
                        "kind": conn.kind,
                        "chars": len(text),
                        "duration_ms": int(elapsed * 1000),
                        "usage": result.usage,
                        "usable": usable,
                        "reasoning_chars": result.reasoning_chars,
                    },
                )
            ],
        )
        if not usable:
            # The provider finished the request; it produced nothing a task can use. Recorded above, but it is not an
            # answer, so the run does not complete. Nothing is sent again (a repair prompt would be a second request).
            only = " The model produced only reasoning." if result.reasoning_chars else ""
            await self._fail(ctx, "EMPTY_MODEL_RESPONSE", f"The model finished but gave no answer.{only}")
        return result, text, message_id

    async def _connection_failed(self, ctx: RunCtx, exc: ConnectionFailure) -> None:
        if exc.uncertain:
            ctx.state["pending"] = {**(ctx.state.get("pending") or {"kind": "model"}), "uncertain": True}
            await self._pause(ctx, "uncertain_submission")
        if exc.code in RECOVERABLE:
            await self._pause(ctx, exc.code.lower())
        if exc.code == "CANCELLED":
            raise asyncio.CancelledError
        await self._fail(ctx, exc.code, exc.message)

    @staticmethod
    def _limits(limits: dict[str, Any]) -> policy.Limits:
        return policy.Limits(int(limits["max_steps"]), int(limits["max_tool_calls"]), float(limits["timeout_s"]))

    def _stop(self, ctx: RunCtx, limits: dict[str, Any], *, pending: bool) -> str | None:
        """Why no further step may be started. A step left unfinished (``pending``) is not counted again."""
        steps = 0 if pending else ctx.state["step"]
        if self.deps.shared_loop_policy:
            return self._limits(limits).stop(steps=steps, active_s=ctx.active_s)
        if not pending and steps >= int(limits["max_steps"]):
            return "STEP_LIMIT"
        return "RUN_TIMEOUT" if ctx.active_s > float(limits["timeout_s"]) else None

    async def _handle_call(
        self, ctx: RunCtx, name: str, arguments: Any, call_id: str | None, limits: dict[str, Any], *, native: bool
    ) -> None:
        key = policy.call_key(name, arguments)
        repeats = ctx.state["recent"].count(key)
        if self.deps.shared_loop_policy:
            refused = self._limits(limits).refuse_call(
                calls=ctx.state["tool_calls"], recent=ctx.state["recent"], key=key
            )
        elif ctx.state["tool_calls"] >= int(limits["max_tool_calls"]):
            refused = "TOOL_LIMIT"
        else:
            refused = "LOOP_DETECTED" if repeats >= 2 else None
        if refused == "TOOL_LIMIT":
            await self._fail(ctx, refused, f"The agent reached its limit of {limits['max_tool_calls']} tool calls.")
        if refused == "LOOP_DETECTED":
            await self._fail(ctx, refused, "The agent repeated the same action several times and was stopped.")
        ctx.state["recent"] = policy.remember(ctx.state["recent"], key)
        ctx.state["tool_calls"] += 1
        obs = await run_tool_call(self.deps, ctx, name, arguments, call_id)
        if repeats == 1:
            obs = {**obs, "note": "You already made this exact call. Use its result; do not repeat it."}
        self._add_observation(ctx, native=native, name=name, call_id=call_id, obs=obs)

    def _add_observation(
        self, ctx: RunCtx, *, native: bool, name: str, call_id: str | None, obs: dict[str, Any]
    ) -> None:
        body = json.dumps(obs, ensure_ascii=False, default=str)
        if native:
            ctx.state["scratch"].append(
                ChatMessage(role="tool", content=body, tool_call_id=call_id, name=name).model_dump()
            )
        else:
            ctx.state["scratch"].append(
                ChatMessage(role="tool", content=f"OBSERVATION: {body}", name=name).model_dump()
            )

    async def _checkpoint(self, ctx: RunCtx) -> None:
        ctx.state["pending"] = None
        await tx(self.deps, ctx, events=[("checkpoint.created", {"step": int(ctx.state["step"])})])

    async def _complete(self, ctx: RunCtx, message_id: str, text: str) -> None:
        await self._guardrail(ctx, text, "answer")

        async def save(s: Any) -> None:
            run = await s.get(Run, ctx.run_id)
            if run is not None:
                run.answered_by = ctx.state.get("answered_by") or run.connection_id
            if not ctx.conversation_id:
                return
            s.add(
                Message(
                    id=message_id,
                    organization_id=ctx.organization_id,
                    conversation_id=ctx.conversation_id or "",
                    run_id=ctx.run_id,
                    role="assistant",
                    content=text,
                    meta={"steps": ctx.state["step"], "tool_calls": ctx.state["tool_calls"]},
                )
            )
            if ctx.conversation_id:
                conv = await s.get(Conversation, ctx.conversation_id)
                if conv is not None:
                    conv.updated_at = time.time()

        ctx.state["pending"] = None
        await tx(
            self.deps,
            ctx,
            status="completed",
            output=text,
            finished=True,
            events=[
                ("agent.message", {"message_id": message_id, "content": text, "final": True}),
                ("agent.completed", {}),
                ("run.completed", {"output_chars": len(text), "steps": int(ctx.state["step"])}),
            ],
            extra=save,
        )


def shutdown_tasks(runtime: NativeReActRuntime) -> list[asyncio.Task[None]]:
    """Cancel live runs without marking them cancelled: they stay ``running`` and startup recovery pauses them."""
    tasks = list(runtime._tasks.values())
    for t in tasks:
        t.cancel()
    return tasks
