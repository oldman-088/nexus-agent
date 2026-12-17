"""A mission parked while its last recovery check is being recorded must not stay ``recovering`` for good."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from app.connections.base import ConnectionFailure
from app.db.models import Mission, OperationRecovery
from app.workforce import prompts as P
from app.workforce import recovery
from sqlalchemy import select

from .conftest import Env
from .team_helpers import drive, make_team, new_mission
from .test_provider_routing import Kind, conn_row


async def test_parking_during_the_last_check_still_asks_the_owner(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    t = await make_team(env, coders=1)

    class Unsafe(Kind):
        delivery = "unsafe"

        def _reply(self, user: str, system: str) -> str:
            if "Coder" in (system.splitlines()[0] if system else ""):
                P.field(user, "Task title")
                raise ConnectionFailure("bridge_timeout", "No answer; the prompt may have arrived.", uncertain=True)
            return super()._reply(user, system)

    conn = Unsafe(await conn_row(env, "u"), "custom")

    async def build(_s: Any, _r: Any) -> Unsafe:
        return conn

    env.c.workforce.d.build_connection = build
    last_check_has_read_the_mission = asyncio.Event()
    park = env.c.workforce._wait_for_recovery
    record = recovery.audit

    async def park_late(*args: Any) -> bool:
        await asyncio.wait_for(last_check_has_read_the_mission.wait(), 30)
        return await park(*args)

    async def record_slowly(s: Any, org: str, action: str, **kw: Any) -> Any:
        if action == "mission.needs_intervention":
            async with env.c.db.session() as other:
                states = list((await other.execute(select(OperationRecovery.state))).scalars())
            if states.count(recovery.NEEDS) == 1:  # this one is the second and last
                last_check_has_read_the_mission.set()
                for _ in range(200):
                    async with env.c.db.session() as other:
                        status = (await other.execute(select(Mission.status))).scalar_one()
                    if status == "recovering":
                        break
                    await asyncio.sleep(0.05)
        return await record(s, org, action, **kw)

    monkeypatch.setattr(env.c.workforce, "_wait_for_recovery", park_late)
    monkeypatch.setattr(recovery, "audit", record_slowly)
    m = await new_mission(
        env,
        t["team"]["id"],
        auto_approve_plan=True,
        limits={"max_replans": 0, "max_retries": 0, "call_retry_wait_s": 0, "recovery_backoff_s": 0},
    )
    d = await drive(env, m["id"], wait_s=45, until=("completed", "failed", "cancelled", "needs_intervention"))
    assert last_check_has_read_the_mission.is_set()
    assert d["mission"]["status"] == "needs_intervention", d["mission"]
