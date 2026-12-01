"""Helpers for the team/mission tests: a demo-model team and a driver that plays the owner."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from .conftest import Env


async def make_team(
    env: Env,
    *,
    coders: int = 2,
    pattern: str = "hierarchical",
    delay: int = 15,
    limits: dict[str, int] | None = None,
    reviewer: bool = True,
) -> dict[str, Any]:
    conn = (
        await env.api(
            "POST",
            "/connections",
            json={"kind": "custom", "name": "Demo", "config": {"engine": "demo", "delay_ms": delay}},
        )
    ).json()
    cid = conn["id"]

    async def agent(name: str, color: str, instructions: str = "") -> dict[str, Any]:
        return await env.make_agent(
            name=name, connection_id=cid, avatar_color=color, role=name, instructions=instructions
        )

    manager = await agent("Planner", "#a78bfa")
    members = [{"agent_id": manager["id"], "role": "manager", "capabilities": ["planning"]}]
    coder_agents = []
    for i in range(coders):
        c = await agent(f"Coder {chr(65 + i)}", "#34d399")
        coder_agents.append(c)
        members.append({"agent_id": c["id"], "role": "coder", "capabilities": ["python"]})
    rev = None
    if reviewer:
        rev = await agent("Reviewer", "#f59e0b")
        members.append({"agent_id": rev["id"], "role": "reviewer", "capabilities": []})
    r = await env.api(
        "POST", "/teams", json={"name": "Dev team", "pattern": pattern, "limits": limits or {}, "members": members}
    )
    assert r.status_code == 201, r.text
    return {"team": r.json(), "manager": manager, "coders": coder_agents, "reviewer": rev, "connection": conn}


async def new_mission(env: Env, team_id: str, objective: str = "Build a greeting module", **kw: Any) -> dict[str, Any]:
    r = await env.api("POST", "/missions", json={"team_id": team_id, "title": "Greeter", "objective": objective, **kw})
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


async def detail(env: Env, mission_id: str) -> dict[str, Any]:
    return (await env.api("GET", f"/missions/{mission_id}")).json()  # type: ignore[no-any-return]


async def drive(
    env: Env,
    mission_id: str,
    *,
    approve_plan: bool = True,
    approve_tools: bool = True,
    until: tuple[str, ...] = ("completed", "failed", "cancelled"),
    wait_s: float = 60.0,
    decide: Any = None,
) -> dict[str, Any]:
    """Play the owner: approve the plan and every pending approval until the mission reaches a state in ``until``."""
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        d = await detail(env, mission_id)
        status = d["mission"]["status"]
        if status in until:
            return d
        if status == "awaiting_plan_approval" and approve_plan:
            await env.api("POST", f"/missions/{mission_id}/approve-plan")
        if approve_tools:
            for a in (await env.api("GET", "/approvals")).json()["approvals"]:
                approve = decide(a) if decide else True
                await env.api(
                    "POST",
                    f"/approvals/{a['id']}/{'approve' if approve else 'reject'}",
                    json={"reason": "ok" if approve else "no"},
                )
        await asyncio.sleep(0.05)
    d = await detail(env, mission_id)
    raise AssertionError(
        f"mission stuck in {d['mission']['status']}: "
        f"tasks={[(t['key'], t['status']) for t in d['tasks']]} error={d['mission']['error']}"
    )


async def events(env: Env, run_id: str) -> list[dict[str, Any]]:
    return (await env.api("GET", f"/runs/{run_id}/events?limit=2000")).json()["events"]  # type: ignore[no-any-return]
