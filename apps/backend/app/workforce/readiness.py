"""Before a plan is approved: are the browser profiles of the team open, signed in and ready to answer?

A plan approved while a worker's page asks for a sign-in would start, spend the other accounts' messages and then
stand still. Only browser connections bound to a profile are looked at; every other kind reports its own trouble when
it is used."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from sqlalchemy import select

from app.connections.base import ConnectionFailure
from app.db.models import Agent, ProviderConnection, TeamMember

from .context import WorkforceDeps, load_member_spec

_READY = ("ok", "busy")


async def not_ready(deps: WorkforceDeps, organization_id: str, team_id: str) -> list[str]:
    """One line per team member whose profile cannot take a request now. Empty: everything is ready."""
    profiles: dict[str, tuple[Any, list[str]]] = {}
    async with deps.db.session() as s:
        members = (
            (await s.execute(select(TeamMember).where(TeamMember.team_id == team_id).order_by(TeamMember.position)))
            .scalars()
            .all()
        )
        for member in members:
            agent = await s.get(Agent, member.agent_id)
            if agent is None or agent.deleted_at is not None or not agent.enabled:
                continue
            spec = await load_member_spec(s, agent)
            row = await s.get(ProviderConnection, str(spec.get("connection_id") or ""))
            if row is None or row.organization_id != organization_id or row.kind != "browser_session":
                continue
            profile = str((row.config or {}).get("profile_id") or "")
            if not profile:
                continue
            if profile not in profiles:
                profiles[profile] = (await deps.build_connection(s, row), [])
            profiles[profile][1].append(agent.name)

    async def look(conn: Any, names: list[str]) -> str | None:
        with contextlib.suppress(ConnectionFailure):  # health says what is wrong below
            await conn.ensure_tab(launch=True)
        health = await conn.health()
        return None if health.state in _READY else f"{', '.join(names)}: {health.detail or health.state}"

    found = await asyncio.gather(*(look(conn, names) for conn, names in profiles.values()))
    return [line for line in found if line]
