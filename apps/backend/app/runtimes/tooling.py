"""One tool call: validate, optional approval, execute, audit, events."""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.db.models import Approval
from app.sandbox.manager import RunRef, WorkspaceHandle
from app.services import external_ops as ext
from app.services import policies
from app.services.audit import audit
from app.tools.platform import PlatformContext
from app.tools.registry import ToolError

from .context import RunCtx, RunEnded, RuntimeDeps, tx


async def run_tool_call(
    deps: RuntimeDeps, ctx: RunCtx, name: str, arguments: Any, call_id: str | None = None
) -> dict[str, Any]:
    """Returns the observation dict (``{"ok": true, "output": …}`` or ``{"ok": false, "error": …}``)."""
    call_id = call_id or f"call_{uuid.uuid4().hex[:12]}"  # only labels events and messages; it is not an identity
    spec = ctx.spec
    started = time.monotonic()

    def failed(code: str, message: str) -> dict[str, Any]:
        return {"ok": False, "error": {"code": code, "message": message}}

    extra = await deps.extra_tools(ctx.organization_id) if deps.extra_tools else {}
    try:
        prepared = deps.gateway.prepare(
            allowed=list(spec.get("tools", [])),
            tool_config=dict(spec.get("tool_config", {})),
            approval_tools=list(spec.get("approval_tools", [])),
            name=name,
            arguments=arguments,
            extra=extra,
            permissions=spec.get("permissions"),
        )
    except ToolError as exc:
        denied_code = exc.code
        await tx(
            deps,
            ctx,
            events=[
                (
                    "tool.execution.failed",
                    {"call_id": call_id, "tool": name, "code": exc.code, "message": exc.message, "duration_ms": 0},
                )
            ],
            extra=lambda s: _audit(
                s,
                ctx,
                "permission.denied" if denied_code == "permission_denied" else "tool.denied",
                name,
                {"code": denied_code},
            ),
        )
        return failed(exc.code, exc.message)

    by_policy = False  # this approval is given by the organization's policy, not waited for
    if prepared.requires_approval:
        async with deps.db.session() as s:
            policy = await policies.policy_of(s, ctx.organization_id, policies.tool_category(prepared.tool.risk))
        if policy == policies.DISABLED:
            message = "This action is turned off by the approval policy."
            await tx(
                deps,
                ctx,
                events=[
                    (
                        "tool.execution.failed",
                        {
                            "call_id": call_id,
                            "tool": name,
                            "code": "disabled_by_policy",
                            "message": message,
                            "duration_ms": 0,
                        },
                    )
                ],
                extra=lambda s: _audit(s, ctx, "tool.denied", name, {"code": "disabled_by_policy"}),
            )
            return failed("disabled_by_policy", message)
        approval_id = (
            (ctx.state.get("pending") or {}).get("approval_id")
            if (ctx.state.get("pending") or {}).get("kind") == "approval"
            else None
        )
        if approval_id is None:
            by_policy = policy == policies.AUTO
            approval_id = new_id("apr")
            ctx.state["pending"] = {
                "kind": "approval",
                "approval_id": approval_id,
                "call_id": call_id,
                "tool": name,
                "input": prepared.input,
            }

            async def create(s: AsyncSession) -> None:
                s.add(
                    Approval(
                        id=approval_id,
                        organization_id=ctx.organization_id,
                        run_id=ctx.run_id,
                        agent_id=ctx.agent_id,
                        tool_name=name,
                        tool_input=prepared.input,
                        status="approved" if by_policy else "pending",
                        decided_at=time.time() if by_policy else None,
                        reason=f"Approved by policy ({policies.tool_category(prepared.tool.risk)}: auto)."
                        if by_policy
                        else "",
                    )
                )
                await s.flush()
                await audit(
                    s,
                    ctx.organization_id,
                    "approval.requested",
                    agent_id=ctx.agent_id,
                    target_type="approval",
                    target_id=approval_id,
                    details={"tool": name},
                )

            events = [
                (
                    "approval.requested",
                    {"approval_id": approval_id, "call_id": call_id, "tool": name, "input": prepared.input},
                )
            ]
            if by_policy:
                events.append(
                    (
                        "approval.approved",
                        {
                            "approval_id": approval_id,
                            "tool": name,
                            "reason": f"Approved by policy ({policies.tool_category(prepared.tool.risk)}: auto).",
                        },
                    )
                )
            await tx(deps, ctx, status=None if by_policy else "waiting_approval", events=events, extra=create)
        waited_from = time.monotonic()
        decided = await deps.approvals.wait(approval_id)  # already approved when the policy gave it: returns at once
        ctx.excluded_s += time.monotonic() - waited_from  # waiting for a person does not use up the run's time
        ctx.state["pending"] = None
        await tx(deps, ctx, status="running")
        if decided.status != "approved":
            await tx(
                deps,
                ctx,
                events=[
                    (
                        "tool.execution.failed",
                        {
                            "call_id": call_id,
                            "tool": name,
                            "code": "rejected",
                            "message": "The owner rejected this action.",
                            "duration_ms": 0,
                        },
                    )
                ],
            )
            return failed(
                "rejected", "The owner rejected this action." + (f" Reason: {decided.reason}" if decided.reason else "")
            )

    # The identity of this action is made HERE, from the run and WHAT is being done, never from the id the model (or the
    # provider) attached to the call. The same action asked again after a crash has the same identity, so the ledger
    # can recognise it; an action that was really done and observed before gets the next number.
    what = ext.digest({"tool": name, "input": prepared.input})[:16]
    done = ctx.state.setdefault("op_done", {})
    # (inside a mission, several tasks share one run: each task's actions are its own)
    scope = "" if ctx.owns_run else f"{ctx.task_id}:{ctx.state.get('op_scope', '')}:"
    op_key = f"tool:{ctx.run_id}:{scope}{what}:{int(done.get(what, 0))}"

    def observed() -> None:  # the result reached the agent: asking for the same thing again is a new action
        done[what] = int(done.get(what, 0)) + 1

    if not prepared.tool.read_only and not ctx.owns_run and ctx.task_id:
        earlier = await ext.of_replaced_tasks(
            deps.db,
            organization_id=ctx.organization_id,
            run_id=ctx.run_id,
            task_id=ctx.task_id,
            target=name,
            input_value={"tool": name, "input": prepared.input},
        )
        if int(done.get(what, 0)) < len(earlier):
            status, output = earlier[int(done.get(what, 0))]
            observed()
            await tx(
                deps,
                ctx,
                events=[
                    (
                        "tool.execution.failed",
                        {
                            "call_id": call_id,
                            "tool": name,
                            "code": "already_done" if status == "succeeded" else "operation_blocked",
                            "message": "The task this one replaces already did this; it was not run again.",
                            "duration_ms": 0,
                        },
                    )
                ],
                extra=lambda s: _audit(s, ctx, "tool.not_repeated", name, {"earlier_status": status}),
            )
            if status == "succeeded":
                return {"ok": True, "output": output}
            return failed(
                "operation_blocked",
                "This action may already have run for the task this one replaces. It was not run again; the owner "
                "can check whether it took effect.",
            )

    if not prepared.tool.read_only:
        op = await ext.begin(
            deps.db,
            organization_id=ctx.organization_id,
            key=op_key,
            kind="tool_call",
            target=name,
            idempotency="none",  # nothing is assumed: a tool that may have run is never run again on a guess
            agent_id=ctx.agent_id,
            run_id=ctx.run_id,
            input_value={"tool": name, "input": prepared.input},
        )
        if op.action == "conflict":
            message = "This action's identity was already used for different input. Nothing was run."
            await tx(
                deps,
                ctx,
                events=[
                    (
                        "tool.execution.failed",
                        {
                            "call_id": call_id,
                            "tool": name,
                            "code": "operation_conflict",
                            "message": message,
                            "duration_ms": 0,
                        },
                    )
                ],
            )
            return failed("operation_conflict", message)
        if op.action in ("replay", "confirmed"):  # this very action already ran: do not run it twice
            observed()
            return {"ok": True, "output": op.output}  # (a confirmed one says honestly that no result was recorded)
        if op.action == "blocked":
            message = (
                "This action may already have run: its result was never recorded. It was not run again. "
                "Check whether it took effect; the owner can mark it as done or not done."
            )
            await tx(
                deps,
                ctx,
                events=[
                    (
                        "tool.execution.failed",
                        {
                            "call_id": call_id,
                            "tool": name,
                            "code": "outcome_unknown",
                            "message": message,
                            "duration_ms": 0,
                        },
                    )
                ],
            )
            return failed("outcome_unknown", message)
    await tx(
        deps,
        ctx,
        events=[("tool.execution.started", {"call_id": call_id, "tool": name, "input": prepared.input})],
        extra=lambda s: _audit(s, ctx, "tool.execute", name, {"risk": prepared.tool.risk}),
    )
    try:
        workspace = (
            WorkspaceHandle(deps.sandbox, RunRef(ctx.organization_id, ctx.run_id, ctx.agent_id))
            if deps.sandbox is not None
            else None
        )
        platform = PlatformContext(deps.db, ctx.organization_id, ctx.agent_id, ctx.conversation_id, ctx.user_id)
        output = await asyncio.wait_for(deps.gateway.execute(prepared, workspace, platform), prepared.tool.timeout_s)
    except ToolError as exc:
        await _record(
            deps, ctx, prepared.tool.read_only, op_key, "failed", error={"code": exc.code, "message": exc.message}
        )
        observed()
        ms = int((time.monotonic() - started) * 1000)
        await tx(
            deps,
            ctx,
            events=[
                (
                    "tool.execution.failed",
                    {"call_id": call_id, "tool": name, "code": exc.code, "message": exc.message, "duration_ms": ms},
                )
            ],
        )
        return failed(exc.code, exc.message)
    except TimeoutError:
        # The tool may have done its work before the clock ran out: that is "unknown", not "failed".
        await _record(deps, ctx, prepared.tool.read_only, op_key, "unknown", note="timed out")
        ms = int((time.monotonic() - started) * 1000)
        await tx(
            deps,
            ctx,
            events=[
                (
                    "tool.execution.failed",
                    {
                        "call_id": call_id,
                        "tool": name,
                        "code": "timeout",
                        "message": "The tool took too long.",
                        "duration_ms": ms,
                    },
                )
            ],
        )
        return failed("timeout", "The tool took too long.")
    except (asyncio.CancelledError, Exception):
        # Stopped or crashed while the tool may have been working: the outcome is not known. Never "failed".
        await asyncio.shield(_record(deps, ctx, prepared.tool.read_only, op_key, "unknown", note="interrupted"))
        raise
    await _record(deps, ctx, prepared.tool.read_only, op_key, "succeeded", output=output)
    observed()
    ms = int((time.monotonic() - started) * 1000)
    await tx(
        deps,
        ctx,
        events=[("tool.execution.completed", {"call_id": call_id, "tool": name, "output": output, "duration_ms": ms})],
    )
    return {"ok": True, "output": output}


async def _record(
    deps: RuntimeDeps,
    ctx: RunCtx,
    read_only: bool,
    key: str,
    status: str,
    *,
    output: Any = None,
    error: dict[str, Any] | None = None,
    note: str = "",
) -> None:
    if not read_only:
        await ext.finish(
            deps.db,
            organization_id=ctx.organization_id,
            key=key,
            status=status,
            output=output,
            error=error,
            note=note,
            agent_id=ctx.agent_id,
        )


async def _audit(s: AsyncSession, ctx: RunCtx, action: str, tool: str, details: dict[str, Any]) -> None:
    await audit(
        s,
        ctx.organization_id,
        action,
        agent_id=ctx.agent_id,
        target_type="tool",
        target_id=tool,
        details={"run_id": ctx.run_id, **details},
    )


__all__ = ["RunEnded", "run_tool_call"]
