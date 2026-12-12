"""The execution report of a mission: what was done, by whom, with which connections, what failed and what it cost.

Built only from what NEXUS recorded. Token counts are the provider's own where it reports them; where it does not, the
report says so instead of estimating. A mission that used the built-in demo model is labelled as such: its results say
nothing about any real model."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import AuthContext
from app.db.models import Agent, Event, ProviderConnection, PullRequest, Review, Task

from .missions import mission_detail
from .provider_status import is_mock, provider_label

RETRIES = ("task.failed", "connection.fallback_used", "mission.replanned", "team.worker_recruited")


async def build(session: AsyncSession, ctx: AuthContext, mission_id: str) -> dict[str, Any]:
    detail = await mission_detail(session, ctx, mission_id)  # checks the permission and the organization
    mission = detail["mission"]
    events = list(
        (
            await session.execute(
                select(Event)
                .where(Event.organization_id == ctx.organization_id, Event.run_id == mission["run_id"])
                .order_by(Event.id)
            )
        ).scalars()
    )
    agents = {
        a.id: a.name
        for a in (await session.execute(select(Agent).where(Agent.organization_id == ctx.organization_id))).scalars()
    }
    tasks = list(
        (await session.execute(select(Task).where(Task.mission_id == mission_id).order_by(Task.position))).scalars()
    )
    keys = {t.id: t.key for t in tasks}

    used: dict[str, dict[str, Any]] = {}
    for e in events:
        if e.event_type != "provider.response.received":
            continue
        p = e.payload
        entry = used.setdefault(
            str(p["connection_id"]), {"calls": 0, "calls_with_usage": 0, "input_tokens": 0, "output_tokens": 0}
        )
        entry["calls"] += 1
        usage = p.get("usage")
        if usage:
            entry["calls_with_usage"] += 1
            entry["input_tokens"] += int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
            entry["output_tokens"] += int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
    connections: list[dict[str, Any]] = []
    for cid, counts in used.items():
        row = await session.get(ProviderConnection, cid)
        if row is None or row.organization_id != ctx.organization_id:
            connections.append({"id": cid, "name": "(removed)", "provider": "unknown", "model": "", "mock": None})
        else:
            connections.append(
                {
                    "id": cid,
                    "name": row.name,
                    "provider": provider_label(row),
                    "model": str((row.config or {}).get("model") or ""),
                    "mock": is_mock(row),
                }
            )
        connections[-1].update(counts)

    reviews = [
        {
            "task": keys.get(pr.task_id or "", ""),
            "pr": pr.number,
            "verdict": r.verdict,
            "summary": r.summary,
            "comments": list(r.comments or []),
            "reviewer": agents.get(r.reviewer_agent_id or "", "owner"),
        }
        for r, pr in (
            await session.execute(
                select(Review, PullRequest)
                .join(PullRequest, PullRequest.id == Review.pr_id)
                .where(PullRequest.mission_id == mission_id)
                .order_by(Review.created_at)
            )
        ).all()
    ]
    return {
        "mission": {k: mission.get(k) for k in ("id", "title", "objective", "status", "error", "replans")},
        "mock": any(c["mock"] for c in connections),
        "tasks": [
            {
                "key": t.key,
                "title": t.title,
                "status": t.status,
                "attempts": t.attempts,
                "worker": agents.get(t.assigned_agent_id or "", ""),
                "error": t.error,
            }
            for t in tasks
        ],
        "reviews": reviews,
        "incidents": [
            {
                "type": e.event_type,
                "task": keys.get(e.task_id or "", ""),
                "code": str(e.payload.get("code") or (e.payload.get("error") or {}).get("code") or ""),
                "message": str(e.payload.get("message") or (e.payload.get("error") or {}).get("message") or "")[:500],
            }
            for e in events
            if e.event_type in RETRIES
        ],
        "connections": connections,
    }


def _line(value: Any) -> str:
    """One line of text written by a model or a tool: it must not be able to add headings or sections."""
    return " ".join(str(value or "").split())


def markdown(report: dict[str, Any]) -> str:
    m = report["mission"]
    lines = [f"# Execution report: {_line(m['title'])}", ""]
    if report["mock"]:
        lines += [
            "**MOCK RUN: the built-in demo model answered at least part of this mission. "
            "These results say nothing about a real model.**",
            "",
        ]
    lines += [f"- Objective: {_line(m['objective'])}", f"- Status: {m['status']}", f"- Replans: {m['replans']}"]
    if m.get("error"):
        lines.append(f"- Error: {m['error'].get('code')}: {_line(m['error'].get('message'))}")
    lines += ["", "## Tasks", ""]
    for t in report["tasks"]:
        error = f" — {t['error'].get('code')}: {_line(t['error'].get('message'))}" if t["error"] else ""
        lines.append(
            f"- {t['key']} {_line(t['title'])}: {t['status']}, {t['attempts']} attempt(s), {t['worker'] or '-'}{error}"
        )
    lines += ["", "## Reviews", ""]
    for r in report["reviews"]:
        said = _line("; ".join(r["comments"]) or r["summary"])
        lines.append(f"- PR #{r['pr']} ({r['task']}) by {r['reviewer']}: {r['verdict']}. {said}")
    lines += ["", "## Failures and retries", ""]
    for i in report["incidents"]:
        lines.append(f"- {i['type']} {i['task']} {i['code']} {_line(i['message'])}".rstrip())
    if not report["incidents"]:
        lines.append("- none recorded")
    lines += ["", "## Connections, models and tokens", ""]
    for c in report["connections"]:
        tokens = (
            f"{c['input_tokens']} in / {c['output_tokens']} out tokens "
            f"(reported for {c['calls_with_usage']} of {c['calls']} calls)"
            if c["calls_with_usage"]
            else "token usage not reported by the provider"
        )
        kind = "MOCK" if c["mock"] else c["provider"]
        lines.append(f"- {_line(c['name'])} [{kind}] {c['model']}: {c['calls']} call(s), {tokens}")
    return "\n".join(lines) + "\n"
