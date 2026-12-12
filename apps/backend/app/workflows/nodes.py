"""What each node type does. Executors receive rendered template values and return ``(output, branch)``."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, cast

from langgraph.types import interrupt
from sqlalchemy import select

from app.connections.base import ChatMessage, ConnectionFailure, GenerationRequest, ModelConnection
from app.connections.gate import connection_slot
from app.core.ids import new_id
from app.core.rbac import AuthContext, Forbidden, require
from app.db.base import Database
from app.db.models import Agent, AgentVersion, Approval, Mission, OrganizationMember, ProviderConnection
from app.sandbox.docker import SandboxError
from app.sandbox.manager import RunRef, SandboxManager, WorkspaceHandle
from app.services import external_ops as ext
from app.services import policies
from app.services.audit import audit
from app.services.errors import AppError
from app.tools.gateway import PreparedCall, ToolGateway
from app.tools.platform import PlatformContext, PlatformError
from app.tools.registry import ToolDef, ToolError

from .definition import render, render_deep

APPROVAL_TOOL = "workflow_approval"
MISSION_OK = ("completed", "completed_with_warnings")
MISSION_DONE = (*MISSION_OK, "failed", "cancelled")

BuildConnection = Callable[[Any, ProviderConnection], Awaitable[ModelConnection]]
# (auth, team_id, title, objective, auto_approve_plan) -> mission id
StartMission = Callable[[AuthContext, str, str, str, bool], Awaitable[str]]


class NodeError(Exception):
    def __init__(self, code: str, message: str, *, uncertain: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.uncertain = uncertain  # a prompt may have been delivered: never retried without the owner


@dataclass
class NodeServices:
    db: Database
    gateway: ToolGateway
    build_connection: BuildConnection
    start_mission: StartMission
    cancel_mission: Callable[[str], Awaitable[None]]
    step_timeout_s: float = 180.0
    poll_s: float = 0.5
    sandbox: SandboxManager | None = None
    extra_tools: Callable[[str], Awaitable[dict[str, ToolDef]]] | None = None


class NodeContext:
    """One node of one run. ``record`` is the node's persisted scratch state, so re-executing it is safe."""

    def __init__(
        self,
        services: NodeServices,
        *,
        run_id: str,
        organization_id: str,
        user_id: str | None,
        agent_versions: dict[str, str],
        node: dict[str, Any],
        record: dict[str, Any],
        save: Callable[..., Awaitable[None]],
        track_agent: Callable[[str], None],
    ) -> None:
        self.s = services
        self.run_id, self.org, self.user_id = run_id, organization_id, user_id
        self.agent_versions = agent_versions
        self.node, self.record, self.save = node, record, save
        self.track_agent = track_agent

    # ------------------------------------------------------------------ approval
    async def approval(self, tool: str, payload: dict[str, Any]) -> bool:
        """Create the approval once, then stop the graph here until a person decided."""
        approval_id = self.record.get("approval_id")
        if approval_id is None:
            approval_id = new_id("apr")
            await self.save(
                status="waiting",
                approval_id=approval_id,
                events=[
                    (
                        "approval.requested",
                        {"approval_id": approval_id, "call_id": self.node["id"], "tool": tool, "input": payload},
                    ),
                    ("workflow.node.waiting", {"approval_id": approval_id, "reason": "approval"}),
                ],
                extra=lambda s: s.add(
                    Approval(
                        id=approval_id,
                        organization_id=self.org,
                        run_id=self.run_id,
                        agent_id="",
                        tool_name=tool,
                        tool_input=payload,
                    )
                ),
            )
        # Raises on the first pass; returns once the engine resumed this node after a decision.
        interrupt({"approval_id": approval_id})
        async with self.s.db.session() as s:
            row = await s.get(Approval, approval_id)
        if row is None or row.status not in ("approved", "rejected"):
            raise NodeError("approval_unavailable", "The approval was not decided.")
        return row.status == "approved"

    async def approve_by_policy(self, tool: str, payload: dict[str, Any], category: str) -> None:
        """Record an approval that the organization's policy gives (once: a re-run of the node finds it and moves on).

        The records are the same as for a person's approval (a decided Approval row and the two events), so history
        and audit stay whole; only the waiting is skipped. Never used for an explicit approval node.
        """
        if self.record.get("approval_id") is not None:
            return
        approval_id = new_id("apr")
        reason = f"Approved by policy ({category}: auto)."
        await self.save(
            status="running",
            approval_id=approval_id,
            events=[
                (
                    "approval.requested",
                    {"approval_id": approval_id, "call_id": self.node["id"], "tool": tool, "input": payload},
                ),
                ("approval.approved", {"approval_id": approval_id, "tool": tool, "reason": reason}),
            ],
            extra=lambda s: s.add(
                Approval(
                    id=approval_id,
                    organization_id=self.org,
                    run_id=self.run_id,
                    agent_id="",
                    tool_name=tool,
                    tool_input=payload,
                    status="approved",
                    decided_at=time.time(),
                    reason=reason,
                )
            ),
        )

    # ------------------------------------------------------------------ tools
    def workspace(self) -> WorkspaceHandle | None:
        if self.s.sandbox is None:
            return None
        return WorkspaceHandle(self.s.sandbox, RunRef(self.org, self.run_id, None, "langgraph"))

    async def code(self, tool: str, field: str, code: str, previous: Any, force_approval: bool) -> dict[str, Any]:
        """A Python or Shell node. The code is literal; data reaches it only through the file ``input.txt``."""
        workspace = self.workspace()
        if workspace is None:
            raise NodeError("sandbox_unavailable", "There is no sandbox.")
        text = previous if isinstance(previous, str) else json.dumps(previous, ensure_ascii=False)
        try:
            await workspace.manager.write(workspace.ref, "input.txt", text)
        except SandboxError as exc:
            raise NodeError(exc.code, exc.message) from exc
        output = await self.tool(tool, {field: code}, [], force_approval)
        if output["exit_code"] != 0:
            raise NodeError("command_failed", f"Exit code {output['exit_code']}: {output['output'][-300:]}")
        return output

    async def authorize(self, action: str) -> None:
        """The person whose run this is must STILL be allowed to run tools here when the node executes (they may have
        been removed or demoted since the run started). A refusal is audited and is final."""
        async with self.s.db.session() as s:
            role = (
                await s.execute(
                    select(OrganizationMember.role).where(
                        OrganizationMember.organization_id == self.org, OrganizationMember.user_id == self.user_id
                    )
                )
            ).scalar_one_or_none()
            try:
                if role is None:
                    raise Forbidden("workflows:write")
                require(AuthContext(self.user_id or "", self.org, role, ""), "workflows:write")
            except Forbidden as exc:
                await audit(
                    s,
                    self.org,
                    "permission.denied",
                    user_id=self.user_id,
                    target_type="workflow_node",
                    target_id=self.node["id"],
                    details={"run_id": self.run_id, "action": action, "permission": exc.permission},
                )
                await s.commit()
                raise NodeError("forbidden", f"Missing permission: {exc.permission}") from exc

    async def tool(self, name: str, arguments: Any, hosts: list[str], force_approval: bool) -> dict[str, Any]:
        extra = await self.s.extra_tools(self.org) if self.s.extra_tools else {}
        try:
            call: PreparedCall = self.s.gateway.prepare(
                extra=extra,
                allowed=[name],
                tool_config={name: {"allowed_hosts": hosts}},
                approval_tools=[name] if force_approval else [],
                name=name,
                arguments=arguments,
            )
        except ToolError as exc:
            raise NodeError(exc.code, exc.message) from exc
        if call.requires_approval:
            # The organization's approval policy for this kind of tool (same rule as in chats): disabled never runs,
            # auto is only ever possible for low-risk tools, human (the default) waits for a person.
            category = policies.tool_category(call.tool.risk)
            async with self.s.db.session() as s:
                policy = await policies.policy_of(s, self.org, category)
            if policy == policies.DISABLED:
                message = "This action is turned off by the approval policy."
                await self.save(
                    status="failed",
                    events=[
                        (
                            "tool.execution.failed",
                            {
                                "call_id": self.node["id"],
                                "tool": name,
                                "code": "disabled_by_policy",
                                "message": message,
                                "duration_ms": 0,
                            },
                        )
                    ],
                )
                raise NodeError("disabled_by_policy", message)
            if policy == policies.AUTO:
                await self.approve_by_policy(name, call.input, category)
            elif not await self.approval(name, call.input):
                raise NodeError("approval_rejected", "The owner rejected this tool call.")
        call_id = self.node["id"]
        await self.authorize(f"tool:{name}")
        # The same safety net as a tool call in a chat: what was done is written down, and an action that may have
        # happened (a timeout, a crash, a restart that re-runs this node) is never run again on a guess.
        op_key = ""
        if not call.tool.read_only:
            what = ext.digest({"tool": name, "input": call.input})[:16]
            op_key = f"workflow:{self.run_id}:{call_id}:{what}:{int(self.record.get('attempt', 0))}"
            op = await ext.begin(
                self.s.db,
                organization_id=self.org,
                key=op_key,
                kind="tool_call",
                target=name,
                idempotency="none",
                run_id=self.run_id,
                input_value={"tool": name, "input": call.input},
            )
            if op.action in ("replay", "confirmed"):
                return cast("dict[str, Any]", op.output)  # this node already did this: its recorded result stands
            if op.action in ("blocked", "conflict"):
                raise NodeError(
                    "outcome_unknown" if op.action == "blocked" else "operation_conflict",
                    "This action may already have run and its result was never recorded. It was not run again. "
                    "The owner can mark it as done or not done."
                    if op.action == "blocked"
                    else "This action's identity was already used for different input. Nothing was run.",
                    uncertain=op.action == "blocked",
                )
        await self.save(
            status="running",
            events=[("tool.execution.started", {"call_id": call_id, "tool": name, "input": call.input})],
        )
        started = time.monotonic()

        async def record(status: str, **kw: Any) -> None:
            if op_key:
                await ext.finish(self.s.db, organization_id=self.org, key=op_key, status=status, **kw)

        def ms() -> int:
            return int((time.monotonic() - started) * 1000)

        async def record_audit(outcome: str) -> None:
            async with self.s.db.session() as s:
                await audit(
                    s,
                    self.org,
                    "tool.execute",
                    user_id=self.user_id,
                    target_type="tool",
                    target_id=name,
                    details={"run_id": self.run_id, "node_id": call_id, "outcome": outcome},
                )
                await s.commit()

        try:
            async with asyncio.timeout(max(self.s.step_timeout_s, call.tool.timeout_s)):
                platform = PlatformContext(self.s.db, self.org, None, None, self.user_id)
                output = await self.s.gateway.execute(call, self.workspace(), platform)
        except (asyncio.CancelledError, Exception) as exc:
            if not isinstance(exc, (ToolError, TimeoutError)):
                # stopped or crashed while the tool may have been working: the outcome is not known, never "failed"
                await asyncio.shield(record("unknown", note="interrupted"))
                raise
            if isinstance(exc, TimeoutError):
                await record("unknown", note="timed out")  # it may have done its work before the clock ran out
            else:
                await record("failed", error={"code": exc.code, "message": exc.message})
            code = exc.code if isinstance(exc, ToolError) else "timeout"
            message = exc.message if isinstance(exc, ToolError) else "The tool took too long."
            await self.save(
                events=[
                    (
                        "tool.execution.failed",
                        {"call_id": call_id, "tool": name, "code": code, "message": message, "duration_ms": ms()},
                    )
                ]
            )
            await record_audit(code)
            raise NodeError(code, message, uncertain=isinstance(exc, TimeoutError) and bool(op_key)) from exc
        await record("succeeded", output=output)
        await self.save(
            events=[
                ("tool.execution.completed", {"call_id": call_id, "tool": name, "output": output, "duration_ms": ms()})
            ]
        )
        await record_audit("ok")
        return output

    # ------------------------------------------------------------------ agent
    async def agent(self, agent_id: str, prompt: str) -> str:
        """One model turn with the agent's pinned version. Tools are separate nodes."""
        async with self.s.db.session() as s:
            agent = await s.get(Agent, agent_id)
            if agent is None or agent.organization_id != self.org or agent.deleted_at is not None:
                raise NodeError("agent_missing", "That agent no longer exists.")
            if not agent.enabled:
                raise NodeError("agent_disabled", f"{agent.name} is disabled.")
            version = await s.get(AgentVersion, self.agent_versions.get(agent_id, ""))
            if version is None:
                raise NodeError("agent_version_missing", "The agent version of this run was not found.")
            spec = version.spec
            row = await s.get(ProviderConnection, spec.get("connection_id") or "")
            if row is None or row.organization_id != self.org or not row.enabled:
                raise NodeError("no_connection", f"{agent.name} has no usable connection.")
            try:
                conn = await self.s.build_connection(s, row)
            except ConnectionFailure as exc:
                raise NodeError(exc.code, exc.message) from exc
        self.track_agent(agent_id)
        system = "\n".join(
            x
            for x in (f"You are {spec.get('name')}. {spec.get('role', '')}", spec.get("goal"), spec.get("instructions"))
            if x
        )
        settings = spec.get("model_settings") or {}
        await self.authorize("agent:model")
        attempt = int(self.record.get("attempt", 0))
        # The same safety net as every other call that reaches a provider: this node's call has ONE identity per
        # attempt number. The attempt number only moves when the owner resumes after an uncertain delivery, so an
        # automatic recovery after a crash keeps the identity (and the provider can recognise a repeat), while a
        # delivery that may have happened is never sent again under a guess.
        base_key = f"{self.run_id}:{self.node['id']}:{attempt}"
        op_key = f"workflow-model:{base_key}"
        ledger, epoch = await ext.guarantee_of(conn)
        op = await ext.begin(
            self.s.db,
            organization_id=self.org,
            key=op_key,
            kind="model_call",
            target=row.id,
            idempotency=ledger,
            epoch=epoch,
            agent_id=agent_id,
            run_id=self.run_id,
            input_value={"system": system, "prompt": prompt},
        )
        if op.action == "replay" and isinstance(op.output, str):
            return op.output  # already answered; the crash came before the node's checkpoint
        if op.action == "conflict":
            raise NodeError("operation_conflict", "This call's identity was already used for different content.")
        if op.action in ("confirmed", "replay"):
            raise NodeError(
                "result_unavailable",
                "The owner confirmed this call was delivered but its answer was never recorded. It was not sent again.",
            )
        if op.action == "blocked":
            raise NodeError(
                "outcome_unknown",
                "This call may already have reached the provider and the provider cannot recognise a repeat, so it "
                "was not sent again. The owner can mark it as done or not done.",
                uncertain=True,
            )
        used = list(op.transport_keys)
        current = op.resume_key or ext.unused_key(base_key, used)
        await ext.note_sent(self.s.db, organization_id=self.org, key=op_key, transport_key=current)
        request = GenerationRequest(
            messages=[ChatMessage(role="system", content=system), ChatMessage(role="user", content=prompt)],
            timeout_s=self.s.step_timeout_s,
            max_tokens=settings.get("max_tokens"),
            model=settings.get("model"),
            idempotency_key=current,
        )

        async def settle(status: str, **kw: Any) -> None:
            await ext.finish(self.s.db, organization_id=self.org, key=op_key, status=status, agent_id=agent_id, **kw)

        try:
            # Wait for the connection's turn first: the step's time limit starts when the provider is asked, so a
            # queue behind other requests is never counted as the model being slow.
            async with connection_slot(conn), asyncio.timeout(self.s.step_timeout_s):
                result = await conn.generate(request)
        except TimeoutError as exc:
            # Giving up waiting says nothing about whether the provider got the prompt.
            maybe_sent = ledger != "stateless"
            await settle("unknown" if maybe_sent else "failed", error={"code": "timeout", "message": "timeout"})
            if maybe_sent:
                await self.save(attempt=attempt + 1)
            raise NodeError("timeout", "The model took too long.", uncertain=maybe_sent) from exc
        except ConnectionFailure as exc:
            await settle(
                "unknown" if exc.uncertain else "failed", error={"code": str(exc.code), "message": exc.message}
            )
            if exc.uncertain:
                await self.save(attempt=attempt + 1)  # only an explicit resume by the owner sends again
            raise NodeError(exc.code, exc.message, uncertain=exc.uncertain) from exc
        await settle("succeeded", output=result.content, answered_by=row.id)
        return result.content

    # ------------------------------------------------------------------ team
    async def team(self, config: dict[str, Any], objective: str) -> dict[str, Any]:
        """Start a mission (once) and wait for it. Plan and merge approvals happen on the mission itself."""
        mission_id = self.record.get("mission_id")
        if mission_id is None:
            async with self.s.db.session() as s:
                role = (
                    await s.execute(
                        select(OrganizationMember.role).where(
                            OrganizationMember.organization_id == self.org, OrganizationMember.user_id == self.user_id
                        )
                    )
                ).scalar_one_or_none()
            if role is None:
                raise NodeError("forbidden", "The person who started this run is no longer a member.")
            ctx = AuthContext(self.user_id or "", self.org, role, "")
            try:
                mission_id = await self.s.start_mission(
                    ctx, config["team_id"], config["title"], objective, bool(config.get("auto_approve_plan", False))
                )
            except AppError as exc:
                raise NodeError(exc.code, exc.message) from exc
            except Forbidden as exc:
                raise NodeError("forbidden", f"Missing permission: {exc.permission}") from exc
            await self.save(
                status="waiting",
                mission_id=mission_id,
                events=[("workflow.node.waiting", {"approval_id": None, "reason": "mission"})],
            )
        while True:
            async with self.s.db.session() as s:
                mission = await s.get(Mission, mission_id)
            if mission is None:
                raise NodeError("mission_missing", "The mission no longer exists.")
            if mission.status in MISSION_DONE:
                break
            await asyncio.sleep(self.s.poll_s)
        if mission.status not in MISSION_OK:
            raise NodeError("mission_" + mission.status, f"The mission ended as {mission.status}.")
        return {"mission_id": mission.id, "status": mission.status, "summary": mission.summary or ""}


def _compare(left: str, operator: str, right: str) -> bool:
    if operator in ("greater_than", "less_than"):
        try:
            a, b = float(left), float(right)
        except ValueError as exc:
            raise NodeError("not_a_number", "This comparison needs two numbers.") from exc
        return a > b if operator == "greater_than" else a < b
    checks: dict[str, bool] = {
        "equals": left == right,
        "not_equals": left != right,
        "contains": right in left,
        "not_contains": right not in left,
        "is_empty": not left.strip(),
        "is_not_empty": bool(left.strip()),
    }
    return checks[operator]


async def execute_node(ctx: NodeContext, values: dict[str, Any]) -> tuple[Any, str | None]:
    node = ctx.node
    kind, cfg = node["type"], node["config"]
    previous = values["previous"]
    if kind == "start":
        return values["input"], None
    if kind in ("parallel", "sub_start", "sub_output"):
        return previous, None
    if kind == "sub_input":
        return render(cfg.get("input", "{{previous}}"), values), None
    if kind in ("end", "sub_end"):
        return render(cfg.get("output", "{{previous}}"), values), None
    if kind == "merge":
        items = previous if isinstance(previous, dict) else {"input": previous}
        if cfg.get("mode") == "text":
            return "\n\n".join(
                v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) for v in items.values()
            ), None
        return items, None
    if kind == "condition":
        result = _compare(render(cfg["left"], values), cfg["operator"], render(cfg.get("right", ""), values))
        return result, "true" if result else "false"
    if kind == "human_approval":
        message = render(cfg["message"], values)[:4000]
        approved = await ctx.approval(APPROVAL_TOOL, {"node_id": node["id"], "message": message})
        return {"approved": approved, "message": message}, "approved" if approved else "rejected"
    if kind == "tool":
        args = render_deep(cfg["arguments"], values)
        return await ctx.tool(cfg["tool"], args, cfg.get("allowed_hosts", []), bool(cfg.get("require_approval"))), None
    if kind == "http_request":
        url = render(cfg["url"], values)
        return await ctx.tool("http_get", {"url": url}, cfg["allowed_hosts"], False), None
    if kind in ("python", "shell"):
        tool, field = ("python_exec", "code") if kind == "python" else ("shell", "command")
        approval = bool(cfg.get("require_approval"))
        return await ctx.code(tool, field, cfg["code"], previous, approval), None
    if kind in ("knowledge", "memory"):
        platform = PlatformContext(ctx.s.db, ctx.org, None, None, ctx.user_id)
        try:
            if kind == "knowledge":
                found = await platform.retrieve([cfg["knowledge_base_id"]], render(cfg["query"], values))
                return found, None
            scope = (cfg["scope"], ctx.org if cfg["scope"] == "organization" else ctx.user_id or "")
            text = render(cfg["content"], values)
            if cfg["operation"] == "save":
                return await platform.save(scope[0], text, scope[1]), None
            return await platform.recall(text, [scope]), None
        except PlatformError as exc:
            raise NodeError(exc.code, exc.message) from exc
    if kind == "agent":
        return await ctx.agent(cfg["agent_id"], render(cfg["prompt"], values)), None
    if kind == "team":
        return await ctx.team(cfg, render(cfg["objective"], values)), None
    raise NodeError("unknown_node", f"Unknown node type: {kind}")
