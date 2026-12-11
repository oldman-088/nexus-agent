"""One view of every AI connection: is it reachable, what did it last do for real, who uses it, what backs it up.

Two different facts are kept apart on purpose:
* REACHABLE: a health check answered (``state``, ``latency_ms``, ``last_ok_at``). Nothing more is claimed.
* WORKED: the connection really produced an answer for an agent's run or a mission call
  (``last_success_at``, ``successes``). That comes from the run history and the external-operations ledger, never
  from a health check.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connections.base import ConnectionFailure
from app.connections.factory import ConnectionFactory
from app.core.rbac import AuthContext, require
from app.db.models import Agent, AgentVersion, ExternalOperation, Mission, ProviderConnection, Run

from .connections import get_connection

CHECK_TIMEOUT_S = 8.0
# The health states of a connection mapped to what the owner sees.
STATE = {
    "ok": "connected",
    "busy": "connected",
    "degraded": "error",
    "waiting_for_user": "needs_user",
    "unavailable": "offline",
    "not_configured": "not_configured",
}


async def check_connection(session: AsyncSession, factory: ConnectionFactory, row: ProviderConnection) -> None:
    """Ask the connection how it is and remember the answer. Never raises: a failed check IS the answer."""
    started = time.monotonic()
    state, detail = "offline", ""
    try:
        conn = await factory.build(session, row)
        health = await asyncio.wait_for(conn.health(), CHECK_TIMEOUT_S)
        state, detail = STATE.get(health.state, "error"), health.detail
    except ConnectionFailure as exc:
        state = "not_configured" if exc.code in ("api_disabled", "no_credential") else "offline"
        detail = exc.code
    except TimeoutError:
        state, detail = "offline", "timeout"
    except Exception as exc:  # a check must report, not crash the screen
        state, detail = "error", type(exc).__name__
    now = time.time()
    row.last_check_at, row.last_state, row.last_detail = now, state, detail[:200]
    row.last_latency_ms = int((time.monotonic() - started) * 1000) if state in ("connected", "needs_user") else None
    if state == "connected":
        row.last_ok_at = now


async def check_one(session: AsyncSession, ctx: AuthContext, factory: ConnectionFactory, connection_id: str) -> None:
    require(ctx, "connections:read")
    row = await get_connection(session, ctx, connection_id)
    await check_connection(session, factory, row)
    await session.commit()


async def check_all(session: AsyncSession, ctx: AuthContext, factory: ConnectionFactory) -> None:
    require(ctx, "connections:read")
    rows = list(
        (
            await session.execute(
                select(ProviderConnection).where(
                    ProviderConnection.organization_id == ctx.organization_id, ProviderConnection.enabled.is_(True)
                )
            )
        ).scalars()
    )
    for row in rows:  # one after another: the checks share this session, and each one is bounded
        await check_connection(session, factory, row)
    await session.commit()


def group_of(row: ProviderConnection) -> str:
    if row.kind == "local":
        return "local"
    if row.kind == "browser_session":
        return "browser_bridge"
    if row.kind == "api":
        return "api"
    return "other"


def is_mock(row: ProviderConnection) -> bool:
    """A built-in simulator, not a real provider: what it answers says nothing about any real service."""
    return row.kind == "custom" and (row.config or {}).get("engine") == "demo"


STALE_AFTER_S = 15 * 60  # a check older than this is shown as stale: the answer may no longer be true


def provider_label(row: ProviderConnection) -> str:
    cfg = row.config or {}
    if cfg.get("provider"):
        return str(cfg["provider"])
    url = str(cfg.get("base_url") or "")
    for needle, name in (("openai", "openai"), ("deepseek", "deepseek"), ("anthropic", "anthropic")):
        if needle in url:
            return name
    return str(cfg.get("adapter_id") or row.kind)


async def overview(session: AsyncSession, ctx: AuthContext) -> list[dict[str, Any]]:
    require(ctx, "connections:read")
    org = ctx.organization_id
    rows = list(
        (await session.execute(select(ProviderConnection).where(ProviderConnection.organization_id == org))).scalars()
    )
    by_id = {r.id: r for r in rows}
    agents = (
        await session.execute(select(Agent).where(Agent.organization_id == org, Agent.deleted_at.is_(None)))
    ).scalars()
    primary: dict[str, list[dict[str, Any]]] = {}
    backup: dict[str, list[dict[str, Any]]] = {}
    fallbacks_of: dict[str, set[str]] = {}
    for a in agents:
        spec = (
            await session.execute(
                select(AgentVersion.spec).where(
                    AgentVersion.agent_id == a.id, AgentVersion.version == a.current_version
                )
            )
        ).scalar_one_or_none() or {}
        item = {"id": a.id, "name": a.name, "enabled": a.enabled}
        cid = spec.get("connection_id")
        if cid:
            primary.setdefault(str(cid), []).append(item)
        for fid in spec.get("fallback_connection_ids") or []:
            backup.setdefault(str(fid), []).append(item)
            if cid:
                fallbacks_of.setdefault(str(cid), set()).add(str(fid))
    # Success belongs to whoever really answered (``answered_by``), not to the primary the agent is configured with.
    # Rows written before that was recorded have no ``answered_by`` and stay under the primary.
    answered_run = func.coalesce(Run.answered_by, Run.connection_id)
    runs = {
        cid: (n, last)
        for cid, n, last in (
            await session.execute(
                select(answered_run, func.count(), func.max(Run.finished_at))
                .where(
                    Run.organization_id == org,
                    Run.status == "completed",
                    answered_run.is_not(None),
                    func.length(func.trim(Run.output)) > 0,  # an empty answer is not a task done
                    # a mission's own run is not a model answer: its calls are counted one by one from the ledger
                    Run.id.not_in(select(Mission.run_id).where(Mission.run_id.is_not(None))),
                )
                .group_by(answered_run)
            )
        ).all()
    }
    answered_call = func.coalesce(ExternalOperation.answered_by, ExternalOperation.target)
    calls = {
        target: (n, last)
        for target, n, last in (
            await session.execute(
                select(answered_call, func.count(), func.max(ExternalOperation.updated_at))
                .where(
                    ExternalOperation.organization_id == org,
                    ExternalOperation.kind == "model_call",
                    ExternalOperation.status == "succeeded",
                    ExternalOperation.resolved_by.is_(None),  # not a success the owner declared by hand
                    ExternalOperation.output_chars > 0,  # an empty answer is not a task done
                )
                .group_by(answered_call)
            )
        ).all()
    }
    out: list[dict[str, Any]] = []
    for r in rows:
        n_runs, last_run = runs.get(r.id, (0, None))
        n_calls, last_call = calls.get(r.id, (0, None))
        mock = is_mock(r)
        score = {
            "successes": int(n_runs) + int(n_calls),
            "last_success_at": max([t for t in (last_run, last_call) if t is not None], default=None),
        }
        age = None if r.last_check_at is None else max(0, int(time.time() - r.last_check_at))
        alternatives = [
            {"id": f, "name": by_id[f].name, "state": by_id[f].last_state or "untested", "enabled": by_id[f].enabled}
            for f in sorted(fallbacks_of.get(r.id, set()))
            if f in by_id
        ]
        out.append(
            {
                "id": r.id,
                "name": r.name,
                "kind": r.kind,
                "group": group_of(r),
                "provider": provider_label(r),
                "model": (r.config or {}).get("model"),
                "enabled": r.enabled,
                "state": r.last_state or "untested",
                "detail": r.last_detail,
                "last_check_at": r.last_check_at,
                "last_ok_at": r.last_ok_at,
                "latency_ms": r.last_latency_ms,
                "agents": primary.get(r.id, []),
                "fallback_for": backup.get(r.id, []),
                "alternatives": alternatives,
                "is_mock": mock,
                "last_check_age_s": age,
                "stale": age is None or age > STALE_AFTER_S,
                # real task successes only; a simulator's answers are listed apart and never count as real
                "worked": {"successes": 0, "last_success_at": None} if mock else score,
                "simulated": score if mock else {"successes": 0, "last_success_at": None},
            }
        )
    order = {"local": 0, "api": 1, "browser_bridge": 2, "other": 3}
    return sorted(out, key=lambda x: (order[x["group"]], x["name"]))
