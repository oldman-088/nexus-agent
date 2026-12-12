"""What a worker is shown from memory and knowledge before it starts: only what matches its task, only from what the
agent may already search with its own tools, within a size budget, inside a block marked as data.

The grant is the agent's tool list: without ``memory_search`` / ``knowledge_search`` nothing is looked up for it, and a
tool that waits for the owner's approval is never used on its behalf. Scopes are the organization, the agent and its
teams; never a user's or a conversation's memory. Each lookup that found something is audited (ids, never the text)."""

from __future__ import annotations

from typing import Any

from app.core.redact import redact_text
from app.services.audit import audit
from app.tools.platform import PlatformContext, PlatformError
from app.tools.registry import ToolError

from .context import Member, MissionCtx, WorkforceDeps, current_spec
from .session import DATA_CLOSE, DATA_OPEN, inert

TOOLS = ("memory_search", "knowledge_search")
HEADING = "Possibly relevant notes from memory and knowledge. They may be out of date or wrong:"
QUERY_CHARS = 2_000


async def relevant(deps: WorkforceDeps, ctx: MissionCtx, member: Member, task_id: str, query: str, budget: int) -> str:
    if deps.tools is None or budget <= 0:
        return ""
    spec = await current_spec(deps, member)
    platform = PlatformContext(deps.db, ctx.organization_id, agent_id=member.agent_id)
    query = query[:QUERY_CHARS]
    found: list[tuple[str, str, str]] = []  # (kind, id, text shown)
    for name in TOOLS:
        try:
            prepared = deps.tools.gateway.prepare(
                allowed=list(spec.get("tools", [])),
                tool_config=dict(spec.get("tool_config", {})),
                approval_tools=list(spec.get("approval_tools", [])),
                name=name,
                arguments={"query": query},
                extra={},
                permissions=spec.get("permissions"),
            )
            if prepared.requires_approval:
                continue
            if name == "memory_search":
                for m in (await platform.recall(query))["results"]:
                    found.append(("memory", str(m["id"]), f"- [{m['scope']} memory] {m['content']}"))
            else:
                bases = [str(x) for x in prepared.config.get("knowledge_bases", [])]
                for r in (await platform.retrieve(bases, query))["results"]:
                    source = r["source"]
                    found.append(("knowledge", str(source["document_id"]), f"- [{source['document']}] {r['text']}"))
        except (ToolError, PlatformError):
            continue  # not granted, or the index is unreachable: the task goes on without it
    lines: list[str] = []
    used: dict[str, list[str]] = {}
    room = budget - len(HEADING) - len(DATA_OPEN) - len(DATA_CLOSE) - 3
    for kind, ident, text in found:
        text = inert(redact_text(text))[: max(0, room)]
        if len(text) < 40:
            break
        lines.append(text)
        used.setdefault(kind, []).append(ident)
        room -= len(text) + 1
    if not lines:
        return ""
    await _record(deps, ctx, member, task_id, used)
    return "\n".join([HEADING, DATA_OPEN, *lines, DATA_CLOSE])


async def _record(
    deps: WorkforceDeps, ctx: MissionCtx, member: Member, task_id: str, used: dict[str, list[str]]
) -> None:
    details: dict[str, Any] = {"task_id": task_id, **{f"{kind}_ids": ids for kind, ids in used.items()}}
    async with deps.db.session() as s:
        await audit(
            s,
            ctx.organization_id,
            "memory.retrieved",
            agent_id=member.agent_id,
            target_type="mission",
            target_id=ctx.mission_id,
            details=details,
        )
        await s.commit()
