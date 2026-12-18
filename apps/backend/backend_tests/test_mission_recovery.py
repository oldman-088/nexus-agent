"""A mission keeps working around an unknown outcome and settles it without doing anything twice.

MOCK: a scripted provider stands in for the browser bridge (it recognises keys and can be asked what became of one).
Real SQLite, the real engine, ledger and recovery scheduler. No real provider is contacted."""

from __future__ import annotations

import asyncio
import io
import itertools
import json
import re
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.connections.base import ConnectionFailure, GenerationChunk, GenerationRequest, OperationStatus
from app.connections.demo import DemoConnection
from app.core.config import Settings
from app.db.models import ExternalOperation, OperationRecovery
from app.main import create_app
from app.workforce import prompts as P
from app.workforce.recovery import RecoveryScheduler
from sqlalchemy import select

from .conftest import PASSWORD, Env, fresh_state
from .team_helpers import detail, drive, make_team, new_mission

CORE, TESTS, README = "Write the core module", "Write the tests", "Write the README"
DONE = ("completed", "completed_with_warnings", "failed", "cancelled")
FAST = {"call_retries": 0, "recovery_backoff_s": 0.05, "recovery_backoff_max_s": 0.1, "retry_backoff_s": 0}


class Provider(DemoConnection):
    """Does the work, then loses the answer for the prompts named in ``lose`` (once each).

    ``says`` is what it reports when asked about a lost request: completed | failed | pending | unknown | absent."""

    def __init__(self, *lose: str, says: str = "completed", mode: str = "provider") -> None:
        super().__init__("conn_provider", 0)
        self.lose = set(lose)
        self.says: dict[str, str] = {}
        self.default_says = says
        self.mode = mode
        self.sends: list[tuple[str | None, str]] = []  # (key, what was asked)
        self.answers: dict[str, tuple[str, str]] = {}  # key -> (label, the answer that was produced)
        self.lookups: list[str] = []
        self.hold: dict[str, asyncio.Event] = {}
        self.lookup_gate: asyncio.Event | None = None
        self.asked = asyncio.Event()

    async def guarantee(self) -> tuple[str, str | None]:
        return (self.mode, "epoch-1") if self.mode == "provider" else (self.mode, None)

    @staticmethod
    def label(prompt: str) -> str:
        first = prompt.splitlines()[0]
        if first == P.WORKER:
            return P.field(prompt, "Task title")
        if first == P.REVIEWER:
            return "review " + re.search(r"^Pull request #\d+: (.*)$", prompt, re.M).group(1)  # type: ignore[union-attr]
        return first

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        prompt = next(m.content for m in reversed(request.messages) if m.role == "user")
        label = self.label(prompt)
        self.sends.append((request.idempotency_key, label))
        if label in self.hold:
            await self.hold[label].wait()
        text = self._reply(prompt, "")
        if label in self.lose:
            self.lose.discard(label)
            assert request.idempotency_key
            self.answers[request.idempotency_key] = (label, text)
            raise ConnectionFailure("stream_ended", "The answer was lost.", uncertain=True)
        yield GenerationChunk(text=text)

    async def lookup(self, key: str) -> OperationStatus:
        self.lookups.append(key)
        self.asked.set()
        if self.lookup_gate is not None:
            await self.lookup_gate.wait()
        label, text = self.answers.get(key, ("", ""))
        state = self.says.get(label, self.default_says)
        return OperationStatus(state, text if state == "completed" else "", epoch="epoch-1")  # type: ignore[arg-type]

    def sent(self, label: str) -> list[str | None]:
        return [k for k, what in self.sends if what == label]


async def start(
    env: Env, provider: Provider, *, limits: dict[str, float] | None = None, scheduler: bool = False, **kw: Any
) -> str:
    """A team of two coders and a reviewer, all on ``provider``. With ``scheduler=False`` the test runs the checks."""
    team = await make_team(env, coders=2)

    async def build(_s: Any, _row: Any) -> Provider:
        return provider

    env.c.workforce.d.build_connection = build
    await env.c.recovery.stop()
    if scheduler:
        env.c.recovery.interval_s = 0.05
        env.c.recovery.start()
    m = await new_mission(env, team["team"]["id"], auto_approve_plan=True, limits={**FAST, **(limits or {})}, **kw)
    return str(m["id"])


_passes = itertools.count(1)


async def check(env: Env, later_s: float | None = None) -> int:
    """One pass of the scheduler, late enough that every waiting check is due: each pass is later than the last."""
    return await env.c.recovery.tick(now=time.time() + (later_s or 3600 * next(_passes)))


def tasks(d: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {t["title"]: t for t in d["tasks"]}


async def _stuck(env: Env, mission_id: str, d: dict[str, Any]) -> str:
    """Everything needed to tell a slow machine from a mission that stopped moving: what each task is, what the ledger
    holds, the last events, and where every coroutine of the engine is waiting."""
    where = io.StringIO()
    for task in asyncio.all_tasks():
        if "app/workforce/" in repr(task.get_coro()):
            task.print_stack(limit=12, file=where)
    events = await env.api("GET", f"/runs/{d['mission']['run_id']}/events")
    return "\n".join(
        [
            f"mission {d['mission']['status']} {d['mission'].get('error')}",
            f"tasks {[(t['key'], t['title'], t['status'], t['attempts']) for t in d['tasks']]}",
            f"ledger {[(o.kind, o.status, o.task_id) for o in await ledger(env, mission_id)]}",
            f"last events {[e['event_type'] for e in events.json().get('events', [])][-15:]}",
            where.getvalue()[-8000:],
        ]
    )


async def until(env: Env, mission_id: str, predicate: Any, wait_s: float = 30) -> dict[str, Any]:
    """Play the owner (approve merges) until the mission looks like ``predicate``."""
    deadline = time.monotonic() + wait_s
    while True:
        d = await detail(env, mission_id)
        if predicate(d):
            return d
        for a in (await env.api("GET", "/approvals")).json()["approvals"]:
            await env.api("POST", f"/approvals/{a['id']}/approve", json={"reason": "ok"})
        assert time.monotonic() < deadline, await _stuck(env, mission_id, d)
        await asyncio.sleep(0.05)


async def ledger(env: Env, mission_id: str) -> list[ExternalOperation]:
    async with env.c.db.session() as s:
        rows = await s.execute(select(ExternalOperation).where(ExternalOperation.mission_id == mission_id))
        return list(rows.scalars())


async def records(env: Env) -> list[OperationRecovery]:
    async with env.c.db.session() as s:
        return list((await s.execute(select(OperationRecovery).order_by(OperationRecovery.created_at))).scalars())


# ------------------------------------------------------------------------------------------ the acceptance criterion
async def test_one_mission_gets_through_an_uncertain_operation_without_any_help(env: Env) -> None:
    """One agent loses an answer; NEXUS sets it aside, does the rest, finds out what happened, resumes the dependent
    task and delivers. The scheduler runs on its own and nobody resolves anything."""
    provider = Provider(CORE, says="completed")
    mission = await start(env, provider, scheduler=True)
    d = await drive(env, mission, until=DONE)
    assert d["mission"]["status"] == "completed", d["mission"]
    assert d["mission"]["summary"] and {t["status"] for t in d["tasks"]} == {"completed"}
    assert len(provider.sent(CORE)) == 1  # the work was asked for once; its answer was recovered, not redone
    assert len(provider.lookups) == 1
    assert len(d["pull_requests"]) == 3 and len(d["tasks"]) == 3
    assert [r["decision"] for r in d["recovery"]] == ["confirmed_success"]
    assert {o.status for o in await ledger(env, mission)} == {"succeeded"}


async def test_independent_work_goes_on_while_the_dependent_task_waits(env: Env) -> None:
    provider = Provider(CORE, says="pending")
    provider.hold[TESTS] = asyncio.Event()
    mission = await start(env, provider)
    d = await until(env, mission, lambda d: d["mission"]["status"] == "running_with_blocked_tasks")
    t = tasks(d)
    assert t[CORE]["status"] == "unresolved" and t[CORE]["error"]["code"] == "OUTCOME_UNKNOWN"
    assert t[README]["status"] == "pending" and t[README]["state"] == "blocked"
    provider.hold[TESTS].set()
    d = await until(env, mission, lambda d: d["mission"]["status"] == "recovering")
    assert tasks(d)[TESTS]["status"] == "completed"  # finished although another task's outcome is unknown
    assert not provider.sent(README)  # it needs the unknown result, so it was not started
    assert d["mission"]["summary"] is None and d["mission"]["error"] is None

    await check(env)  # still running at the provider: nothing changes and nothing is sent
    d = await detail(env, mission)
    assert d["mission"]["status"] == "recovering" and d["recovery"][0]["decision"] == "still_running"
    assert len(provider.sent(CORE)) == 1

    provider.says[CORE] = "completed"
    await check(env)
    d = await drive(env, mission, until=DONE)
    assert d["mission"]["status"] == "completed", d["mission"]
    assert len(provider.sent(CORE)) == 1 and len(provider.sent(README)) == 1


async def test_a_confirmed_failure_is_retried_as_a_new_attempt(env: Env) -> None:
    provider = Provider(CORE, says="failed")
    mission = await start(env, provider)
    await until(env, mission, lambda d: d["mission"]["status"] == "recovering")
    await check(env)
    d = await drive(env, mission, until=DONE)
    assert d["mission"]["status"] == "completed", d["mission"]
    first, second = provider.sent(CORE)
    assert first != second and tasks(d)[CORE]["attempts"] == 2
    statuses = sorted(o.status for o in await ledger(env, mission) if o.op_key.split(":")[2] == tasks(d)[CORE]["id"])
    assert statuses == ["failed", "succeeded"]


async def test_a_confirmed_failure_is_not_retried_beyond_the_limit(env: Env) -> None:
    provider = Provider(CORE, says="failed")
    mission = await start(env, provider, limits={"max_retries": 0, "max_replans": 0})
    await until(env, mission, lambda d: d["mission"]["status"] == "recovering")
    await check(env)
    d = await drive(env, mission, until=DONE)
    assert d["mission"]["status"] == "failed" and d["mission"]["error"]["code"] == "TASK_FAILED"
    assert len(provider.sent(CORE)) == 1


async def test_a_request_the_provider_never_received_is_sent_with_the_same_key(env: Env) -> None:
    provider = Provider(CORE, says="absent")
    mission = await start(env, provider)
    await until(env, mission, lambda d: d["mission"]["status"] == "recovering")
    await check(env)
    d = await drive(env, mission, until=DONE)
    assert d["mission"]["status"] == "completed", d["mission"]
    first, second = provider.sent(CORE)
    assert first == second and d["recovery"][0]["decision"] == "never_received_resend_same_key"


async def test_lasting_doubt_backs_off_stops_checking_and_asks_the_owner(env: Env) -> None:
    provider = Provider(CORE, says="unknown")
    mission = await start(
        env, provider, limits={"recovery_backoff_s": 10, "recovery_backoff_max_s": 25, "recovery_max_checks": 3}
    )
    await until(env, mission, lambda d: d["mission"]["status"] == "recovering")
    assert await env.c.recovery.tick() == 0  # not due yet: no tight loop
    waits: list[float] = []
    later = 0.0
    for _ in range(3):
        later += 3600
        assert await check(env, later) == 1
        (rec,) = await records(env)
        if rec.state == "waiting":
            waits.append(round(rec.next_check_at - rec.last_checked_at))  # type: ignore[operator]
    assert waits == [20, 25]  # doubled, then capped
    d = await detail(env, mission)
    assert d["mission"]["status"] == "needs_intervention"
    assert d["recovery"][0]["state"] == "needs_intervention" and d["recovery"][0]["checks"] == 3
    for _ in range(3):
        later += 3600
        assert await check(env, later) == 0  # it has stopped for good
    assert len(provider.lookups) == 3 and len(provider.sent(CORE)) == 1
    (op,) = [o for o in await ledger(env, mission) if o.status == "unknown"]  # never turned into success or failure
    assert tasks(d)[CORE]["status"] == "unresolved" and d["mission"]["summary"] is None

    # the owner looks, finds the answer and records it: the mission finishes from there
    answer = provider.answers[op.transport_keys[-1]][1]  # type: ignore[index]
    r = await env.api(
        "POST",
        f"/external-operations/{op.id}/resolve",
        json={"outcome": "succeeded", "result": answer, "note": "I found the answer in the chat tab."},
    )
    assert r.status_code == 200, r.text
    await check(env, later)
    d = await drive(env, mission, until=DONE)
    assert d["mission"]["status"] == "completed" and len(provider.sent(CORE)) == 1


async def test_a_provider_that_cannot_be_asked_is_never_sent_the_request_again(env: Env) -> None:
    provider = Provider(CORE, mode="none")
    provider.lookup = None  # type: ignore[assignment]
    mission = await start(env, provider)
    d = await until(env, mission, lambda d: d["mission"]["status"] == "recovering")
    await check(env)
    d = await detail(env, mission)
    assert d["mission"]["status"] == "needs_intervention" and d["recovery"][0]["decision"] == "cannot_be_checked"
    assert tasks(d)[TESTS]["status"] == "completed" and len(provider.sent(CORE)) == 1


async def test_a_stateless_model_is_asked_again_on_the_same_connection(env: Env) -> None:
    provider = Provider(CORE, mode="stateless")
    provider.lookup = None  # type: ignore[assignment]
    mission = await start(env, provider)
    await until(env, mission, lambda d: d["mission"]["status"] == "recovering")
    await check(env)
    d = await drive(env, mission, until=DONE)
    assert d["mission"]["status"] == "completed", d["mission"]
    assert len(provider.sent(CORE)) == 2 and d["recovery"][0]["decision"] == "ask_same_provider_again"


async def test_a_stateless_model_that_keeps_losing_the_answer_is_not_asked_forever(env: Env) -> None:
    class Always(Provider):
        async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
            prompt = next(m.content for m in reversed(request.messages) if m.role == "user")
            if self.label(prompt) == CORE:
                self.sends.append((request.idempotency_key, CORE))
                raise ConnectionFailure("stream_ended", "The answer was lost.", uncertain=True)
            async for chunk in super().stream(request):
                yield chunk

    provider = Always(mode="stateless")
    provider.lookup = None  # type: ignore[assignment]
    mission = await start(env, provider, limits={"recovery_max_checks": 3})
    later = 0.0
    for _ in range(8):
        d = await until(env, mission, lambda d: d["mission"]["status"] in ("recovering", "needs_intervention"))
        if d["mission"]["status"] == "needs_intervention":
            break
        later += 3600
        await check(env, later)
    assert d["mission"]["status"] == "needs_intervention"
    assert len(provider.sent(CORE)) == 4  # the first time and one per allowed check
    assert len(await records(env)) == 1  # one operation, one record


async def test_two_unknown_outcomes_are_settled_one_by_one(env: Env) -> None:
    provider = Provider(CORE, TESTS, says="pending")
    mission = await start(env, provider)
    d = await until(env, mission, lambda d: d["mission"]["status"] == "recovering")
    assert [tasks(d)[x]["status"] for x in (CORE, TESTS)] == ["unresolved", "unresolved"]
    provider.says[CORE] = "completed"
    await check(env, 3600)
    await check(env, 7200)  # one check per connection in a pass
    d = await until(
        env, mission, lambda d: tasks(d)[CORE]["status"] == "completed" and d["mission"]["status"] == "recovering"
    )
    assert tasks(d)[TESTS]["status"] == "unresolved" and not provider.sent(README)
    assert d["mission"]["summary"] is None  # not successful while a required outcome is unknown
    provider.says[TESTS] = "completed"
    await check(env, 90_000)
    d = await drive(env, mission, until=DONE)
    assert d["mission"]["status"] == "completed", d["mission"]
    assert [len(provider.sent(x)) for x in (CORE, TESTS, README)] == [1, 1, 1]


async def test_two_checkers_never_work_on_the_same_operation(env: Env) -> None:
    provider = Provider(CORE, says="completed")
    mission = await start(env, provider)
    await until(env, mission, lambda d: d["mission"]["status"] == "recovering")
    provider.lookup_gate = asyncio.Event()
    other = RecoveryScheduler(env.c.workforce)
    later = time.time() + 3600
    first = asyncio.create_task(env.c.recovery.tick(now=later))
    second = asyncio.create_task(other.tick(now=later))
    await asyncio.wait_for(provider.asked.wait(), 10)
    assert await other.tick(now=later + 1) == 0  # the lease is held
    provider.lookup_gate.set()
    assert sorted([await first, await second]) == [0, 1]
    assert len(provider.lookups) == 1
    d = await drive(env, mission, until=DONE)
    assert d["mission"]["status"] == "completed" and len(provider.sent(CORE)) == 1


async def test_a_lost_review_keeps_its_pull_request(env: Env) -> None:
    provider = Provider(f"review {CORE}", says="completed")
    mission = await start(env, provider)
    d = await until(env, mission, lambda d: d["mission"]["status"] == "recovering")
    assert tasks(d)[CORE]["status"] == "unresolved"
    await check(env)
    d = await drive(env, mission, until=DONE)
    assert d["mission"]["status"] == "completed", d["mission"]
    assert len(provider.sent(CORE)) == 1 and len(provider.sent(f"review {CORE}")) == 1
    assert [p["status"] for p in d["pull_requests"]] == ["merged"] * 3


async def test_a_lost_plan_is_recovered_before_anything_else_starts(env: Env) -> None:
    provider = Provider(P.PLANNER, says="completed")
    mission = await start(env, provider)
    d = await until(env, mission, lambda d: d["mission"]["status"] == "recovering")
    assert d["tasks"] == [] and d["mission"]["error"] is None
    await check(env)
    d = await drive(env, mission, until=DONE)
    assert d["mission"]["status"] == "completed", d["mission"]
    assert len(provider.sent(P.PLANNER)) == 1


async def test_an_unknown_optional_request_is_reported_as_a_warning(env: Env) -> None:
    provider = Provider(P.AGGREGATOR, says="pending")
    mission = await start(env, provider)
    d = await drive(env, mission, until=DONE)
    assert d["mission"]["status"] == "completed_with_warnings", d["mission"]
    assert "unknown" in d["mission"]["summary"] and {t["status"] for t in d["tasks"]} == {"completed"}


async def test_cancelling_stops_the_checks_and_keeps_the_outcome_unknown(env: Env) -> None:
    provider = Provider(CORE, says="completed")
    mission = await start(env, provider)
    await until(env, mission, lambda d: d["mission"]["status"] == "recovering")
    r = await env.api("POST", f"/missions/{mission}/cancel")
    assert r.status_code == 200, r.text
    assert await check(env) == 0 and not provider.lookups
    d = await detail(env, mission)
    assert d["mission"]["status"] == "cancelled" and tasks(d)[CORE]["status"] == "cancelled"
    assert [o.status for o in await ledger(env, mission) if o.status != "succeeded"] == ["unknown"]


async def test_replanning_after_another_failure_does_not_duplicate_the_unknown_work(env: Env) -> None:
    class Replanner(Provider):
        replans = 0

        def _reply(self, user: str, system: str) -> str:
            first = user.splitlines()[0]
            if first == P.WORKER and P.field(user, "Task title") == TESTS:
                return "I cannot do this."  # a certain failure, so the manager replans
            if first == P.REPLAN:
                self.replans += 1
                title = CORE if self.replans == 1 else "Check the code by hand"  # first it proposes a copy
                return json.dumps(
                    {"replacements": [{"id": f"r{self.replans}", "title": title, "role": "coder", "depends_on": []}]}
                )
            return super()._reply(user, system)

    provider = Replanner(CORE, says="pending")
    mission = await start(env, provider, limits={"max_retries": 0})
    d = await until(
        env,
        mission,
        lambda d: d["mission"]["status"] == "recovering" and "Check the code by hand" in tasks(d),
    )
    assert provider.replans == 2  # the copy of the unknown task was refused
    assert sorted(t["title"] for t in d["tasks"]) == sorted([CORE, TESTS, README, "Check the code by hand"])
    assert tasks(d)["Check the code by hand"]["status"] == "completed"
    assert len(provider.sent(CORE)) == 1
    keys = [o.op_key for o in await ledger(env, mission)]
    assert len(keys) == len(set(keys))
    provider.says[CORE] = "completed"
    await check(env)
    d = await drive(env, mission, until=DONE)
    assert d["mission"]["status"] == "completed", d["mission"]
    assert len(provider.sent(CORE)) == 1 and len(d["tasks"]) == 4


async def test_another_team_is_not_held_up_by_a_mission_with_an_unknown_outcome(env: Env) -> None:
    provider = Provider(CORE, says="pending")
    first = await start(env, provider)
    await until(env, first, lambda d: d["mission"]["status"] == "recovering")
    other_team = await make_team(env, coders=2)
    second = (await new_mission(env, other_team["team"]["id"], auto_approve_plan=True, limits=FAST))["id"]
    d = await drive(env, second, until=DONE)
    assert d["mission"]["status"] == "completed", d["mission"]
    assert (await detail(env, first))["mission"]["status"] == "recovering"
    provider.says[CORE] = "completed"
    await check(env)
    assert (await drive(env, first, until=DONE))["mission"]["status"] == "completed"


# ------------------------------------------------------------------------------------------ restarts
@asynccontextmanager
async def boot(settings: Settings, provider: Provider, headers: dict[str, str] | None = None) -> AsyncIterator[Env]:
    """The application on the state directory in ``settings``; booting it again is a restart."""
    app = create_app(settings, migrate=False)

    async def build(_s: Any, _row: Any) -> Provider:
        return provider

    app.state.c.workforce.d.build_connection = build
    app.state.c.recovery.interval_s = 0.05
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client,
    ):
        if headers is None:
            r = await client.post("/api/v1/auth/setup", json={"email": "o@example.com", "password": PASSWORD})
            headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
        yield Env(app, app.state.c, client, "", headers, settings.state_dir)


async def test_an_unknown_outcome_is_reconciled_after_the_application_restarts(
    tmp_path: Path, template_db: Path
) -> None:
    settings = fresh_state(tmp_path, template_db)
    provider = Provider(CORE, says="pending")
    async with boot(settings, provider) as env:
        await env.c.recovery.stop()
        team = await make_team(env, coders=2)
        mission = (await new_mission(env, team["team"]["id"], auto_approve_plan=True, limits=FAST))["id"]
        await until(env, mission, lambda d: d["mission"]["status"] == "recovering")
        headers = env.headers
    provider.says[CORE] = "completed"  # it finished while NEXUS was down
    async with boot(settings, provider, headers) as env:
        d = await drive(env, mission, until=DONE)
        assert d["mission"]["status"] == "completed", d["mission"]
    assert len(provider.sent(CORE)) == 1


@pytest.mark.parametrize("mode", ["none", "provider"])
async def test_a_call_cut_off_by_a_restart_comes_back_under_the_same_identity(
    tmp_path: Path, template_db: Path, mode: str
) -> None:
    """The process stops while a request is out. Afterwards the ledger must recognise it: a provider that cannot
    recognise a repeat is asked what happened instead; one that can is sent the very same key."""
    settings = fresh_state(tmp_path, template_db)
    provider = Provider(says="completed", mode=mode)
    provider.hold[CORE] = asyncio.Event()
    async with boot(settings, provider) as env:
        team = await make_team(env, coders=2)
        mission = (await new_mission(env, team["team"]["id"], auto_approve_plan=True, limits=FAST))["id"]
        await until(env, mission, lambda d: bool(provider.sent(CORE)) and tasks(d)[TESTS]["status"] == "completed")
        headers = env.headers
    (key,) = provider.sent(CORE)
    assert key
    answer = DemoConnection("x")._reply(
        f"{P.WORKER}\nTask title: {CORE}\nTask key: t1\nAttempt: 1", ""
    )  # what the provider produced meanwhile
    provider.answers[key] = (CORE, answer)
    del provider.hold[CORE]
    async with boot(settings, provider, headers) as env:
        d = await drive(env, mission, until=DONE)
        assert d["mission"]["status"] == "completed", d["mission"]
        assert tasks(d)[CORE]["attempts"] == 1
    assert provider.sent(CORE) == ([key] if mode == "none" else [key, key])


# ------------------------------------------------------------------------------------------ the manager reconsiders
class Reconsidering(Provider):
    def __init__(self, reply: str, *lose: str, **kw: Any) -> None:
        super().__init__(*lose, **kw)
        self.reply = reply

    def _reply(self, user: str, system: str) -> str:
        return self.reply if user.splitlines()[0] == P.RECONSIDER else super()._reply(user, system)


async def test_the_manager_may_free_a_task_that_does_not_need_the_unknown_result(env: Env) -> None:
    provider = Reconsidering(
        '{"unblock": [{"task": "t3", "reason": "the README only needs the objective"}]}', CORE, says="pending"
    )
    mission = await start(env, provider)
    d = await until(
        env, mission, lambda d: d["mission"]["status"] == "recovering" and tasks(d)[README]["status"] == "completed"
    )
    assert tasks(d)[CORE]["status"] == "unresolved" and d["mission"]["summary"] is None  # still required
    assert len(d["tasks"]) == 3 and len(provider.sent(P.RECONSIDER)) == 1
    audit = (await env.api("GET", "/audit")).json()["entries"]
    assert any(a["action"] == "mission.dependency_removed" for a in audit)
    provider.says[CORE] = "completed"
    await check(env)
    d = await drive(env, mission, until=DONE)
    assert d["mission"]["status"] == "completed", d["mission"]
    assert [len(provider.sent(x)) for x in (CORE, TESTS, README)] == [1, 1, 1]


@pytest.mark.parametrize(
    "reply",
    [
        "I think everything can continue.",  # not an answer
        '{"unblock": [{"task": "t3"}]}',  # no reason
        '{"unblock": [{"task": "t1", "reason": "run it again"}], "tasks": [{"id": "x", "title": "Again"}]}',
    ],
)
async def test_nothing_changes_without_a_clear_reason_and_nothing_can_be_added(env: Env, reply: str) -> None:
    provider = Reconsidering(reply, CORE, says="pending")
    mission = await start(env, provider)
    d = await until(env, mission, lambda d: d["mission"]["status"] == "recovering")
    assert len(d["tasks"]) == 3 and tasks(d)[README]["status"] == "pending" and not provider.sent(README)
    assert len(provider.sent(CORE)) == 1


async def test_reconsidering_can_be_switched_off(env: Env) -> None:
    provider = Reconsidering('{"unblock": [{"task": "t3", "reason": "independent"}]}', CORE, says="pending")
    mission = await start(env, provider, limits={"recovery_replan": 0})
    await until(env, mission, lambda d: d["mission"]["status"] == "recovering")
    assert not provider.sent(P.RECONSIDER) and not provider.sent(README)
