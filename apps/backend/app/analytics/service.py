"""Metrics computed from stored runs and events. Nothing is estimated: what is not reported stays absent."""

from __future__ import annotations

import datetime as dt
import time
from collections import Counter, defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Approval, Event, Run

EVENT_LIMIT = 50_000
_WANTED = (
    "tool.execution.completed",
    "tool.execution.failed",
    "provider.response.received",
    "browser.waiting_for_user",
    "browser.resumed",
    "run.completed",
    "run.failed",
    "run.cancelled",
)


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))]


def _stats(values: list[float]) -> dict[str, Any]:
    return {
        "count": len(values),
        "average": round(sum(values) / len(values), 1) if values else None,
        "p50": percentile(values, 0.5),
        "p95": percentile(values, 0.95),
    }


async def metrics(session: AsyncSession, organization_id: str, days: int, now: float | None = None) -> dict[str, Any]:
    now = now or time.time()
    since = now - days * 86400
    runs = (
        await session.execute(
            select(Run.status, Run.created_at, Run.started_at, Run.finished_at).where(
                Run.organization_id == organization_id, Run.created_at >= since
            )
        )
    ).all()
    statuses = Counter(r.status for r in runs)
    durations = [(r.finished_at - r.started_at) * 1000 for r in runs if r.finished_at and r.started_at]
    per_day: dict[str, int] = defaultdict(int)
    for r in runs:
        per_day[dt.datetime.fromtimestamp(r.created_at, tz=dt.UTC).date().isoformat()] += 1
    first = dt.datetime.fromtimestamp(since, tz=dt.UTC).date()
    last = dt.datetime.fromtimestamp(now, tz=dt.UTC).date()
    calendar = [(first + dt.timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]

    events = list(
        (
            await session.execute(
                select(Event)
                .where(
                    Event.organization_id == organization_id,
                    Event.created_at >= since,
                    Event.event_type.in_(_WANTED),
                )
                .order_by(Event.id.desc())
                .limit(EVENT_LIMIT)
            )
        ).scalars()
    )[::-1]
    tools: dict[str, list[float]] = defaultdict(list)
    tool_failures: Counter[str] = Counter()
    latency: dict[str, list[float]] = defaultdict(list)
    kinds: dict[str, str] = {}
    tokens: dict[str, Counter[str]] = defaultdict(Counter)
    waiting_since: dict[str, float] = {}
    waited: list[float] = []
    for e in events:
        p = e.payload
        if e.event_type.startswith("tool."):
            tools[p["tool"]].append(float(p["duration_ms"]))
            if e.event_type.endswith("failed"):
                tool_failures[p["tool"]] += 1
        elif e.event_type == "provider.response.received":
            cid = p["connection_id"]
            latency[cid].append(float(p["duration_ms"]))
            kinds[cid] = p["kind"]
            for key, value in (p.get("usage") or {}).items():
                if isinstance(value, int):
                    tokens[cid][key] += value
        elif e.event_type == "browser.waiting_for_user" and e.run_id:
            waiting_since.setdefault(e.run_id, e.created_at)
        elif e.run_id in waiting_since:  # resumed, or the run ended while waiting
            waited.append((e.created_at - waiting_since.pop(str(e.run_id))) * 1000)
    waited += [(now - started) * 1000 for started in waiting_since.values()]  # still waiting
    pending = (
        await session.execute(
            select(Approval.id).where(Approval.organization_id == organization_id, Approval.status == "pending")
        )
    ).all()
    finished = statuses["completed"] + statuses["failed"]
    return {
        "days": days,
        "truncated": len(events) >= EVENT_LIMIT,
        "runs": {
            "total": len(runs),
            "by_status": dict(statuses),
            "success_rate": round(statuses["completed"] / finished, 4) if finished else None,
            "duration_ms": _stats(durations),
            "per_day": [{"day": d, "runs": per_day.get(d, 0)} for d in calendar],
        },
        "tools": sorted(
            ({"tool": name, "failed": tool_failures[name], **_stats(v)} for name, v in tools.items()),
            key=lambda x: -x["count"],
        ),
        "connections": [
            {
                "connection_id": cid,
                "kind": kinds[cid],
                "latency_ms": _stats(v),
                "usage": dict(tokens[cid]) or None,  # None: this connection reported no usage
            }
            for cid, v in latency.items()
        ],
        "waiting_for_user_ms": _stats(waited) | {"total": round(sum(waited), 1)},
        "pending_approvals": len(pending),
    }
