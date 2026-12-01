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
from app.services.audit import audit
from app.tools.platform import PlatformContext
from app.tools.registry import ToolError

from .context import RunCtx, RunEnded, RuntimeDeps, tx


async def run_tool_call(
    deps: RuntimeDeps, ctx: RunCtx, name: str, arguments: Any, call_id: str | None = None
) -> dict[str, Any]:
    """Returns the observation dict (``{"ok": true, "output": …}`` or ``{"ok": false, "error": …}``)."""
    call_id = call_id or f"call_{uuid.uuid4().hex[:12]}"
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
            extra=lambda s: _audit(s, ctx, "tool.denied", name, {"code": denied_code}),
        )
        return failed(exc.code, exc.message)

    if prepared.requires_approval:
        approval_id = (
            (ctx.state.get("pending") or {}).get("approval_id")
            if (ctx.state.get("pending") or {}).get("kind") == "approval"
            else None
        )
        if approval_id is None:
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

            await tx(
                deps,
                ctx,
                status="waiting_approval",
                events=[
                    (
                        "approval.requested",
                        {"approval_id": approval_id, "call_id": call_id, "tool": name, "input": prepared.input},
                    )
                ],
                extra=create,
            )
        waited_from = time.monotonic()
        decided = await deps.approvals.wait(approval_id)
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
    ms = int((time.monotonic() - started) * 1000)
    await tx(
        deps,
        ctx,
        events=[("tool.execution.completed", {"call_id": call_id, "tool": name, "output": output, "duration_ms": ms})],
    )
    return {"ok": True, "output": output}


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
