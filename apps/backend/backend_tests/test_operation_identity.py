"""Every model call a mission makes has a stable identity (MOCK: a fake 'bridge-like' connection, no real provider).

The fake behaves like a provider that recognises a repeated idempotency key: its first answer to every prompt is an
UNCERTAIN failure (the prompt may have been delivered). The checks look at what was really sent: every send carries a
key, and a resend carries the very same key (never a new one, never none)."""

from __future__ import annotations

import ast
import asyncio
import pathlib
from collections.abc import AsyncIterator
from typing import Any

from app.connections.base import ConnectionFailure, GenerationChunk, GenerationRequest
from app.connections.demo import DemoConnection
from app.workforce import prompts as P

from .conftest import Env
from .fakes_team import FuncConnection
from .team_helpers import detail, drive, make_team, new_mission
from .test_parallel_execution import plan, planner
from .test_team_leaders import leader_script, led_team

FAST = {"call_retry_wait_s": 0, "call_retries": 2, "retry_backoff_s": 0, "retry_backoff_max_s": 0}


class BridgeLike(FuncConnection):
    """Idempotent by key; every prompt's first delivery ends in an uncertain failure."""

    delivery = "idempotent_key"

    def __init__(self, handler: Any) -> None:
        super().__init__(handler, 0)
        self.sends: list[tuple[str, str | None]] = []
        self.failed_once: set[tuple[str, str | None]] = set()

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        user = request.messages[-1].content
        self.sends.append((user, request.idempotency_key))
        first = (user, request.idempotency_key)
        if first not in self.failed_once:
            self.failed_once.add(first)
            raise ConnectionFailure("link_lost", "the tab dropped", uncertain=True)
        async for chunk in DemoConnection.stream(self, request):
            yield chunk


def install(env: Env, handler: Any) -> BridgeLike:
    conn = BridgeLike(handler)

    async def build(_s: Any, _row: Any) -> BridgeLike:
        return conn

    env.c.workforce.d.build_connection = build
    return conn


def keys_by_prompt(conn: BridgeLike) -> dict[str, list[str | None]]:
    out: dict[str, list[str | None]] = {}
    for prompt, key in conn.sends:
        out.setdefault(prompt, []).append(key)
    return out


def assert_stable(conn: BridgeLike) -> None:
    """Every send has a key; each key was used for ONE prompt; and each key was sent again after its uncertain first
    delivery (so a resend never made up a new identity). The same prompt text may legitimately come back under a new
    key when it is a new attempt of a task."""
    assert conn.sends
    by_key: dict[str, list[str]] = {}
    for prompt, key in conn.sends:
        assert key is not None, f"a send without a key: {prompt[:80]!r}"
        by_key.setdefault(key, []).append(prompt)
    for key, prompts in by_key.items():
        assert len(set(prompts)) == 1, f"one identity, two different requests: {key}"
        assert len(prompts) >= 2, f"{key} was sent once: its uncertain first delivery was not resent under the same key"


def roles(conn: BridgeLike) -> set[str]:
    return {p.splitlines()[0] for p in keys_by_prompt(conn)}


async def test_every_call_path_of_a_led_mission_has_one_stable_key(env: Env) -> None:
    t = await led_team(env, coders=2)
    seen: dict[str, list[str]] = {}
    conn = install(env, leader_script(seen, planner(plan(2))))
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True, limits=FAST)
    d = await drive(env, m["id"], wait_s=120)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert_stable(conn)
    # the planner, the leader's briefs, the workers, the reviewer, the leader's report and the summary all went out
    assert {P.PLANNER, P.LEAD_BRIEF, P.WORKER, P.REVIEWER, P.SQUAD_REPORT, P.AGGREGATOR} <= roles(conn)


async def test_the_selector_calls_have_keys_too(env: Env) -> None:
    t = await make_team(env, coders=2, pattern="selector")
    conn = install(env, planner(plan(2)))
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True, limits=FAST)
    d = await drive(env, m["id"], wait_s=120)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]
    assert_stable(conn)
    assert P.SELECTOR in roles(conn)


async def test_the_support_request_of_a_failed_task_has_a_key(env: Env) -> None:
    t = await led_team(env, coders=2)
    seen: dict[str, list[str]] = {}
    conn = install(env, leader_script(seen, planner(plan(2, chain=False)), fail=("Independent part 1",)))
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True, limits={**FAST, "max_replans": 0})
    await drive(env, m["id"], wait_s=120, until=("completed", "failed", "cancelled"))
    assert "support" in seen
    assert_stable(conn)
    assert P.LEAD_SUPPORT in roles(conn)


async def test_a_replan_is_a_different_invocation_from_the_first_plan(env: Env) -> None:
    t = await make_team(env, coders=2)
    conn = install(env, planner(plan(2, chain=False), fail=("Independent part 1",)))
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True, limits={**FAST, "max_replans": 1})
    await drive(env, m["id"], wait_s=120, until=("completed", "failed", "cancelled"))
    assert_stable(conn)
    plan_keys = {k for p, k in conn.sends if p.splitlines()[0] in (P.PLANNER, P.REPLAN)}
    assert len(plan_keys) >= 2


async def test_a_call_without_an_identity_is_never_resent_after_an_uncertain_delivery(env: Env) -> None:
    """No purpose means no reliable identity: the uncertain failure is raised, not retried with a fresh key."""
    from app.workforce.context import call_role

    t = await make_team(env, coders=1)
    conn = install(env, lambda *_: None)
    m = await new_mission(env, t["team"]["id"], limits=FAST)  # waits for the plan approval
    for _ in range(200):
        if (await detail(env, m["id"]))["mission"]["status"] == "awaiting_plan_approval":
            break
        await asyncio.sleep(0.05)
    ctx = await env.c.workforce._load(m["id"])
    ctx.call_retry_wait_s = 0
    member = ctx.manager
    assert member is not None
    conn.sends.clear()
    conn.failed_once.clear()
    try:
        await call_role(env.c.workforce.d, ctx, member, "hello")
    except ConnectionFailure as exc:
        assert exc.uncertain
    else:  # pragma: no cover
        raise AssertionError("an unkeyed uncertain delivery must not be resent")
    assert len(conn.sends) == 1  # one send, no resend
    conn.sends.clear()
    conn.failed_once.clear()
    out = await call_role(env.c.workforce.d, ctx, member, "hello", purpose="probe:1")
    assert out and [k for _p, k in conn.sends] == [f"{ctx.mission_id}:probe:1"] * 2  # resent with the SAME key
    await env.api("POST", f"/missions/{m['id']}/cancel")


def test_every_call_role_in_the_workforce_names_its_purpose() -> None:
    """A new caller that forgets the purpose would silently lose its identity: this fails first."""
    root = pathlib.Path(__file__).resolve().parents[1] / "app" / "workforce"
    missing: list[str] = []
    for path in root.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            named = isinstance(node, ast.Call) and getattr(node.func, "id", "") == "call_role"
            if named and not any(k.arg == "purpose" for k in node.keywords):  # type: ignore[attr-defined]
                missing.append(f"{path.name}:{node.lineno}")  # type: ignore[attr-defined]
    assert not missing, missing
