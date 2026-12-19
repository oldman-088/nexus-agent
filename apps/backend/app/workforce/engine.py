"""Workforce engine: mission -> plan (task DAG) -> concurrent execution -> replan on failure -> summary.

All progress lives in the database (mission and task rows), so the engine can be started again at any time: it reads the
state and continues. Waiting for the owner (clarification, plan approval, pause) ends the engine task; an API action
changes the state and starts it again.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Coroutine
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connections.base import ConnectionFailure
from app.core.capacity import MAX_PARALLEL
from app.core.ids import new_id
from app.db.models import (
    Agent,
    Approval,
    ExternalOperation,
    Mission,
    ProviderConnection,
    PullRequest,
    Run,
    Task,
    TaskDependency,
    Team,
    TeamMember,
)
from app.services import mission_chat, policies
from app.services.audit import audit
from app.services.provider_status import is_mock

from . import formation as F
from . import prompts as P
from . import readiness, recovery
from .context import (
    NON_WORKERS,
    TERMINAL,
    Member,
    MissionCtx,
    MissionHeld,
    PermissionDenied,
    WorkforceDeps,
    call_role,
    emergency_engaged,
    load_member_spec,
    mtx,
    post_message,
    require_permission,
)
from .plan import PlanError, PlanTask, check_paths, extract_json, parse_planner_reply
from .task_runner import TaskRunner

log = logging.getLogger("nexus.workforce")
TICK_S = 0.2
CANCEL_WAIT_S = 15.0


def _same(title: str) -> str:
    return " ".join(title.lower().split())


class EmergencyStopped(BaseException):
    """A manager call was cut by the emergency stop. Not an Exception: no handler may take it for a model failure."""


class WorkforceEngine:
    def __init__(self, deps: WorkforceDeps) -> None:
        self.d = deps
        self.live: dict[str, MissionCtx] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._cancel_requested: set[str] = set()
        self._again: set[str] = set()  # kicked while running: look again when the current run ends
        self._shutting_down = False

    # ------------------------------------------------------------------ public control
    def kick(self, mission_id: str) -> None:
        """Start (or continue) the engine for a mission unless it is already running.

        A kick while the engine runs is remembered, not dropped: the engine may already have read the mission and be
        on its way out (it saw "waiting for the owner" a moment before the owner answered). It looks again once more
        when it ends."""
        t = self._tasks.get(mission_id)
        if t is not None and not t.done():
            self._again.add(mission_id)
            return
        self._again.discard(mission_id)
        task = asyncio.create_task(self._guard(mission_id))
        self._tasks[mission_id] = task

        def ended(_t: asyncio.Task[None]) -> None:
            if self._tasks.get(mission_id) is task:
                self._tasks.pop(mission_id, None)
            if mission_id in self._again and not self._shutting_down:
                self.kick(mission_id)

        task.add_done_callback(ended)

    def hold(self, mission_id: str, on: bool = True) -> None:
        """The owner paused (or resumed): working sessions must know before their next step, not at the next tick."""
        ctx = self.live.get(mission_id)
        if ctx is not None:
            ctx.pausing = on

    def is_live(self, mission_id: str) -> bool:
        t = self._tasks.get(mission_id)
        return t is not None and not t.done()

    async def cancel(self, mission_id: str) -> None:
        """Cancel the whole engine task (planning, running tasks, approval waits) and close the mission.

        _guard closes it when it had loaded the mission. With no engine, or one cancelled before that, it is closed
        here."""
        self._cancel_requested.add(mission_id)
        self._again.discard(mission_id)  # a resume or approval still waiting for the engine must not restart it
        ctx = self.live.get(mission_id)
        if ctx:
            for _agent, at in list(ctx.live.values()):
                at.cancel()
        engine_task = self._tasks.get(mission_id)
        if engine_task is not None and not engine_task.done():
            engine_task.cancel()
            if engine_task is asyncio.current_task():
                return
            # Answer only once the cancellation is recorded: a process that stops right after must not resume it.
            await asyncio.wait([engine_task], timeout=CANCEL_WAIT_S)
            if not engine_task.done():
                return  # still stopping: _guard records it
        try:
            ctx = await self._load(mission_id)
            if (await self._mission(ctx)).status not in TERMINAL:
                self._cancel_requested.add(mission_id)
                await self._finish_cancel(ctx)
        finally:
            self._cancel_requested.discard(mission_id)

    def stop_agent(self, agent_id: str) -> int:
        """Per-agent stop: cancel what the agent is doing now (the task goes back to the pool for another worker)."""
        n = 0
        for ctx in self.live.values():
            for task_id, (aid, at) in list(ctx.live.items()):
                if aid == agent_id:
                    ctx.stop_reason[task_id] = "agent_stop"
                    at.cancel()
                    n += 1
        return n

    def stop_all(self, organization_id: str) -> None:
        for ctx in self.live.values():
            if ctx.organization_id == organization_id:
                ctx.stops += 1
                for task_id, (_aid, at) in list(ctx.live.items()):
                    ctx.stop_reason[task_id] = "emergency_stop"
                    at.cancel()
                for call in list(ctx.manager_calls):
                    ctx.stopped_calls.add(call)
                    call.cancel()

    async def shutdown(self) -> None:
        self._shutting_down = True
        tasks = list(self._tasks.values())
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(BaseException):  # shutting down
                await t

    # ------------------------------------------------------------------ lifecycle
    async def _guard(self, mission_id: str) -> None:
        ctx: MissionCtx | None = None
        try:
            ctx = await self._load(mission_id)
            self.live[mission_id] = ctx
            await self._reconcile(ctx)
            await self._loop(ctx)
        except asyncio.CancelledError:
            if mission_id in self._cancel_requested and ctx is not None:
                self._again.discard(mission_id)  # kicked while the cancellation was on its way
                await asyncio.shield(self._finish_cancel(ctx))
                return
            raise  # process shutdown: startup recovery pauses the mission
        except Exception:
            log.exception("mission engine crashed", extra={"run_id": mission_id})
            if ctx is not None:
                await self._fail(ctx, "INTERNAL_ERROR", "The mission stopped because of an internal error.")
        finally:
            self.live.pop(mission_id, None)
            self._cancel_requested.discard(mission_id)

    async def _load(self, mission_id: str) -> MissionCtx:
        from app.software_team.gitrepo import Repo

        async with self.d.db.session() as s:
            m = await s.get(Mission, mission_id)
            assert m is not None
            team = await s.get(Team, m.team_id)
            assert team is not None
            rows = (
                (await s.execute(select(TeamMember).where(TeamMember.team_id == team.id).order_by(TeamMember.position)))
                .scalars()
                .all()
            )
            members: list[Member] = []
            for r in rows:
                agent = await s.get(Agent, r.agent_id)
                if agent is None or agent.deleted_at is not None:
                    continue
                members.append(
                    Member(
                        agent.id,
                        agent.name,
                        r.role,
                        list(r.capabilities or []),
                        agent.enabled,
                        await load_member_spec(s, agent),
                        agent.avatar_color,
                    )
                )
            assert m.run_id is not None
            ctx = MissionCtx(m.id, m.organization_id, m.run_id, team.pattern, Repo(self.d.repos_dir / m.id), members)
            ctx.team_id, ctx.temporary = team.id, team.kind == "temporary"
            ctx.require_real = bool(m.limits.get("require_real_model"))
            for member in members:
                conn_id = member.spec.get("connection_id")
                row = await s.get(ProviderConnection, conn_id) if conn_id else None
                if row is not None and is_mock(row):
                    ctx.mock_agents.add(member.agent_id)
            stored = (m.state or {}).get("squads")
            workers_of_team = [x.agent_id for x in members if x.role not in NON_WORKERS]
            if isinstance(stored, dict) and stored:
                ctx.squads = {str(k): [str(i) for i in v] for k, v in stored.items()}
            else:  # a permanent team with a leader: that leader leads all of its workers
                lead = next((x for x in members if x.role == "leader"), None)
                if lead is not None:
                    ctx.squads = {lead.agent_id: workers_of_team}
            ctx.call_timeout_s = float(m.limits.get("call_timeout_s", 180))
            ctx.call_retries = int(m.limits.get("call_retries", 2))
            ctx.call_retry_wait_s = float(m.limits.get("call_retry_wait_s", 30))
            return ctx

    async def _reconcile(self, ctx: MissionCtx) -> None:
        """Make the database agree with git after an interruption, so no task is done or merged twice.

        A process can stop after git merged a branch but before the pull request and task rows were updated. For every
        unfinished task with an open pull request: if main already holds the branch the work is recorded as merged and
        the task completed; otherwise the abandoned pull request is closed and the task starts over.
        """
        async with self.d.db.session() as s:
            m = await s.get(Mission, ctx.mission_id)
            if m is None or m.status in TERMINAL:
                return
            rows = (
                await s.execute(
                    select(PullRequest, Task)
                    .join(Task, Task.id == PullRequest.task_id)
                    .where(
                        PullRequest.mission_id == ctx.mission_id,
                        PullRequest.status.in_(("open", "approved", "merged")),
                        Task.status.in_(("pending", "running", "assigned")),
                    )
                )
            ).all()
            stale = [
                (pr.id, pr.number, pr.branch, pr.task_id, pr.author_agent_id, pr.status)
                for pr, _t in rows
                if pr.status in ("merged", "approved") or not await recovery.pending_review(s, ctx.mission_id, pr.id)
            ]
        for pr_id, number, branch, task_id, author, pr_status in stale:
            try:
                merged = pr_status == "merged" or await ctx.repo.is_merged(branch)
                commit = await ctx.repo.head("main") if merged else ""
            except Exception:
                log.exception("could not check a branch", extra={"run_id": ctx.mission_id})
                continue
            if pr_status == "approved" and not merged:
                continue  # reviewed and approved, not merged yet: the task resumes at its merge (TaskRunner)

            async def fix(
                s: AsyncSession, pr_id: str = pr_id, task_id: str = task_id, merged: bool = merged, commit: str = commit
            ) -> None:
                row = await s.get(PullRequest, pr_id)
                t = await s.get(Task, task_id)
                if row is None or t is None:
                    return
                if merged:
                    if row.status != "merged":
                        row.status, row.merge_commit, row.merged_at = "merged", commit, time.time()
                    t.status, t.error, t.finished_at = "completed", None, time.time()
                else:
                    row.status = "closed"
                    t.status, t.assigned_agent_id = "pending", None

            events: list[tuple[str, dict[str, Any], str | None, str | None]] = (
                [
                    *(
                        []
                        if pr_status == "merged"
                        else [
                            ("pr.merged", {"pr_id": pr_id, "number": number, "merge_commit": commit}, author, task_id)
                        ]
                    ),
                    ("task.completed", {"task_id": task_id, "pr_number": number}, author, task_id),
                ]
                if merged
                else [("pr.closed", {"pr_id": pr_id, "number": number, "reason": "interrupted"}, author, task_id)]
            )
            await mtx(self.d, ctx, extra=fix, events=events)

    async def _mission(self, ctx: MissionCtx) -> Mission:
        async with self.d.db.session() as s:
            m = await s.get(Mission, ctx.mission_id)
            assert m is not None
            return m

    async def _loop(self, ctx: MissionCtx) -> None:
        while True:
            m = await self._mission(ctx)
            if m.status in TERMINAL or m.status in ("awaiting_clarification", "awaiting_plan_approval", "paused"):
                return
            if await emergency_engaged(self.d, ctx.organization_id):
                await self._pause(ctx, "emergency_stop")
                return
            try:
                if m.status == "planning":
                    await self._plan(ctx, m)
                elif m.status in recovery.RUNNING:
                    await self._execute(ctx)
                elif m.status == "aggregating":
                    await self._aggregate(ctx, m)
                else:
                    return
            except EmergencyStopped:
                await self._pause(ctx, "emergency_stop")
                return

    async def _stoppable(self, ctx: MissionCtx, call: Coroutine[Any, Any, str]) -> str:
        """A model call outside any task. An emergency stop cancels it, and none starts while the stop is engaged."""
        stops = ctx.stops
        if await emergency_engaged(self.d, ctx.organization_id) or ctx.stops != stops:
            call.close()
            raise EmergencyStopped
        task = asyncio.create_task(call)
        ctx.manager_calls.add(task)
        try:
            return await task
        except asyncio.CancelledError:
            me = asyncio.current_task()
            if task in ctx.stopped_calls and not (me and me.cancelling()):
                raise EmergencyStopped from None
            raise  # the mission itself is being cancelled or the process is shutting down
        finally:
            ctx.manager_calls.discard(task)
            ctx.stopped_calls.discard(task)

    # ------------------------------------------------------------------ status helpers
    async def _pause(self, ctx: MissionCtx, reason: str) -> None:
        async def reset(s: AsyncSession) -> None:
            for t in (
                await s.execute(
                    select(Task).where(Task.mission_id == ctx.mission_id, Task.status.in_(("running", "assigned")))
                )
            ).scalars():
                t.status, t.assigned_agent_id = "pending", None

        await mtx(
            self.d,
            ctx,
            mission={"status": "paused", "pause_reason": reason},
            run_status="paused",
            extra=reset,
            events=[("run.paused", {"reason": reason}, None, None)],
        )

    async def _fail(self, ctx: MissionCtx, code: str, message: str) -> None:
        async def stop_work(s: AsyncSession) -> None:
            # A task still marked as being worked on in a failed mission would never move again.
            for t in (
                await s.execute(
                    select(Task).where(Task.mission_id == ctx.mission_id, Task.status.in_(("running", "assigned")))
                )
            ).scalars():
                t.status, t.finished_at = "failed", time.time()
                t.error = t.error or {"code": "MISSION_FAILED", "message": "The mission failed while this task ran."}

        await mtx(
            self.d,
            ctx,
            extra=stop_work,
            mission={"status": "failed", "error": {"code": code, "message": message}, "finished_at": time.time()},
            run_status="failed",
            error={"code": code, "message": message},
            finished=True,
            events=[("run.failed", {"code": code, "message": message}, None, None)],
        )
        self.d.checkpoints.drop_mission(ctx.mission_id)
        await mission_chat.post_report(self.d.db, ctx.mission_id)

    async def _finish_cancel(self, ctx: MissionCtx) -> None:
        async def upd(s: AsyncSession) -> None:
            for t in (
                await s.execute(
                    select(Task).where(
                        Task.mission_id == ctx.mission_id,
                        Task.status.in_(("pending", "running", "assigned", "unresolved")),
                    )
                )
            ).scalars():
                t.status = "cancelled"
            await recovery.close_all(s, ctx.mission_id, "mission_cancelled")
            for pr in (
                await s.execute(
                    select(PullRequest).where(
                        PullRequest.mission_id == ctx.mission_id, PullRequest.status.in_(("open", "approved"))
                    )
                )
            ).scalars():
                pr.status = "closed"
            for a in (
                await s.execute(select(Approval).where(Approval.run_id == ctx.run_id, Approval.status == "pending"))
            ).scalars():
                a.status = "expired"

        await mtx(
            self.d,
            ctx,
            mission={"status": "cancelled", "finished_at": time.time()},
            run_status="cancelled",
            finished=True,
            extra=upd,
            events=[("run.cancelled", {"reason": "cancelled by the owner"}, None, None)],
        )
        self.d.checkpoints.drop_mission(ctx.mission_id)
        await mission_chat.post_report(self.d.db, ctx.mission_id)

    # ------------------------------------------------------------------ planning
    async def _plan(self, ctx: MissionCtx, m: Mission) -> None:
        manager = ctx.manager
        if manager is None:
            await self._fail(ctx, "NO_MANAGER", "The team has no manager.")
            return
        try:
            await require_permission(self.d, ctx, manager, "mission.plan")
        except PermissionDenied as exc:
            await self._fail(ctx, "PERMISSION_DENIED", exc.message)
            return
        if (m.state or {}).get("formation") == "auto" and not (m.state or {}).get("formed"):
            if not await self._form_team(ctx, m):
                return
            m = await self._mission(ctx)
        replan = (m.state or {}).get("replan")
        existing_tasks = await self._tasks_of(ctx)
        done_keys = [t.key for t in existing_tasks if t.status == "completed"]
        if replan and replan.get("integration"):
            prompt = P.integration_prompt(m.objective, str(replan["integration"]), done_keys, ctx.team_roster())
        elif replan:
            failed = next((t for t in existing_tasks if t.id == replan["task_id"]), None)
            if failed is None:
                await self._fail(ctx, "REPLAN_FAILED", "The failed task disappeared.")
                return
            prompt = P.replan_prompt(
                m.objective,
                (failed.key, failed.title, failed.role, str((failed.error or {}).get("message", "failed"))),
                done_keys,
                ctx.team_roster(),
                str(replan.get("leader_note") or ""),
                [str(c.get("answer", "")) for c in m.clarifications or [] if c.get("rejected_plan")],
            )
        else:
            missing = [str(x.get("role", "")) for x in ((m.state or {}).get("formed") or {}).get("missing", [])]
            prompt = P.planner_prompt(
                m.objective, list(m.clarifications or []), ctx.team_roster(), 12, missing, await ctx.repo.files("main")
            )
        tasks: list[PlanTask] = []
        warnings: list[str] = []
        question: str | None = None
        problems: list[str] = []
        what = str((replan or {}).get("task_id") or ("integration" if replan else "initial"))
        for _try in (1, 2):
            text = await self._ask(
                ctx,
                manager,
                prompt
                + (f"\nYour previous plan was invalid: {'; '.join(problems)}. Fix these problems." if problems else ""),
                m.id,
                f"plan:r{m.plan_revision}:c{len(m.clarifications or [])}:{what}:t{_try}",
            )
            if text is None:
                return
            try:
                question, tasks, warnings = parse_planner_reply(
                    text, ctx.roles(), existing={t.key for t in existing_tasks}
                )
                bad_paths = check_paths(tasks, await ctx.repo.files("main"))
                if bad_paths:
                    raise PlanError(bad_paths)
                # work whose outcome is still unknown must not be planned a second time under a new name
                open_titles = {_same(t.title): t.key for t in existing_tasks if t.status == "unresolved"}
                copies = [t.key for t in tasks if _same(t.title) in open_titles]
                if copies:
                    raise PlanError(
                        [f"{', '.join(copies)} repeat(s) a task whose outcome is not known yet; do not plan it again"]
                    )
                break
            except PlanError as e:
                problems = e.problems
        else:
            await self._fail(ctx, "PLAN_INVALID", "The planner could not produce a valid plan: " + "; ".join(problems))
            return
        if question:
            await mtx(
                self.d,
                ctx,
                mission={"status": "awaiting_clarification", "clarification": question},
                run_status="paused",
                events=[("agent.waiting", {"reason": "clarification", "position": None}, manager.agent_id, None)],
            )
            return
        wanted = extract_json(text).get("parallel")
        if not (isinstance(wanted, int) and not isinstance(wanted, bool) and wanted >= 1):
            wanted = (m.plan or {}).get("parallel")  # a replan without a new choice keeps the old one
        await self._store_plan(ctx, m, tasks, warnings, replan, wanted)

    async def _form_team(self, ctx: MissionCtx, m: Mission) -> bool:
        """The manager analyses the mission, then the fewest suitable registered workers become a temporary team.

        Returns False when the mission was stopped here (failed). When the analysis cannot be obtained the mission
        keeps its own team, and that is recorded and shown (never silent).
        """
        manager, reviewer = ctx.manager, ctx.reviewer
        if manager is None:
            await self._fail(ctx, "NO_MANAGER", "The team has no manager.")
            return False
        try:
            await require_permission(self.d, ctx, manager, "team.form")
        except PermissionDenied as exc:
            await self._fail(ctx, "PERMISSION_DENIED", exc.message)
            return False
        max_workers = int(m.limits.get("max_workers", MAX_PARALLEL))
        async with self.d.db.session() as s:
            pool = await F.load_pool(s, ctx.organization_id, home_team_id=m.team_id)
        leaders = {manager.agent_id} | ({reviewer.agent_id} if reviewer else set())
        pool = [c for c in pool if c.agent_id not in leaders]
        prompt = P.formation_prompt(m.objective, F.registered_specializations(pool), max_workers)
        analysis: F.Analysis | None = None
        problems: list[str] = []
        for _try in (1, 2):
            text = await self._ask(
                ctx,
                manager,
                prompt
                + (
                    f"\nYour previous analysis was invalid: {'; '.join(problems)}. Fix these problems."
                    if problems
                    else ""
                ),
                m.id,
                f"form:t{_try}",
            )
            if text is None:
                return False
            try:
                analysis = F.parse_analysis(text, max_workers)
                break
            except PlanError as e:
                problems = e.problems
        if analysis is None:
            reason = "analysis_failed: " + "; ".join(problems)
            kept: dict[str, Any] = {
                "team_id": m.team_id,
                "fallback": reason,
                "workers": [],
                "missing": [],
                "shortfall": [],
            }
            await mtx(
                self.d,
                ctx,
                mission={"state": {**(m.state or {}), "formed": kept}},
                events=[
                    (
                        "team.formed",
                        {
                            "mission_id": m.id,
                            "team_id": m.team_id,
                            "complexity": "unknown",
                            "workers": [],
                            "missing": [],
                            "fallback": reason,
                        },
                        manager.agent_id,
                        None,
                    )
                ],
            )
            return True
        selection = F.select_workers(
            analysis, pool, max_workers=max_workers, require_real=bool(m.limits.get("require_real_model"))
        )
        if not selection.picks:
            wanted = ", ".join(x["role"] for x in selection.missing) or "any worker"
            blocked = "; ".join(f"{x['name']}: {x['reason']}" for x in selection.skipped)
            await self._fail(
                ctx,
                "FORMATION_NO_WORKERS",
                f"No registered, available agent matches what this mission needs ({wanted}). "
                "Add or enable suitable agents."
                + (f" Agents that fit but cannot be used now: {blocked}." if blocked else ""),
            )
            return False
        by_agent = {c.agent_id: c for c in pool}
        workers = [
            {
                "agent_id": p.agent_id,
                "name": p.name,
                "role": p.role,
                "for": p.for_need,
                "capabilities": p.capabilities,
                # what it will really run on: shown to the owner so a demo model is never taken for a real one
                "connection": {
                    "provider": by_agent[p.agent_id].provider,
                    "model": by_agent[p.agent_id].model,
                    "mock": by_agent[p.agent_id].mock,
                },
            }
            for p in selection.picks
        ]
        formed: dict[str, Any] = {
            "complexity": analysis.complexity,
            "needs": [
                {"role": n.role, "skills": n.skills, "workers": n.workers, "reason": n.reason} for n in analysis.needs
            ],
            "workers": workers,
            "missing": selection.missing,
            "shortfall": selection.shortfall,
            "skipped": selection.skipped,
            "mock_workers": [p.name for p in selection.picks if next(c.mock for c in pool if c.agent_id == p.agent_id)],
            "home_team_id": m.team_id,
        }
        async with self.d.db.session() as s:
            squads = await F.find_squads(
                s,
                ctx.organization_id,
                selection.picks,
                exclude={manager.agent_id} | ({reviewer.agent_id} if reviewer else set()),
            )
        formed["squads"] = [q.view() for q in squads]
        team_id = new_id("team")

        async def build(s: AsyncSession) -> None:
            home = await s.get(Team, m.team_id)
            mission = await s.get(Mission, m.id)
            assert home is not None and mission is not None
            members = {
                r.agent_id: r
                for r in (await s.execute(select(TeamMember).where(TeamMember.team_id == home.id))).scalars()
            }
            team = await F.create_temporary_team(
                s,
                home=home,
                team_id=team_id,
                mission_id=m.id,
                title=m.title,
                manager=members[manager.agent_id],
                reviewer=members[reviewer.agent_id] if reviewer else None,
                picks=selection.picks,
                leaders=[(q.leader_agent_id, q.capabilities) for q in squads],
            )
            mission.team_id = team.id
            mission.state = {
                **(m.state or {}),
                "formed": {**formed, "team_id": team.id},
                "squads": {q.leader_agent_id: q.worker_ids for q in squads},
            }

        await mtx(
            self.d,
            ctx,
            extra=build,
            events=[
                (
                    "team.formed",
                    {
                        "mission_id": m.id,
                        "team_id": team_id,
                        "complexity": analysis.complexity,
                        "workers": workers,
                        "missing": selection.missing,
                        "fallback": None,
                    },
                    manager.agent_id,
                    None,
                )
            ],
        )
        fresh = await self._load(ctx.mission_id)
        ctx.members, ctx.team_pattern, ctx.team_id, ctx.temporary = (
            fresh.members,
            fresh.team_pattern,
            fresh.team_id,
            fresh.temporary,
        )
        return True

    async def _ask(self, ctx: MissionCtx, member: Member, prompt: str, mission_id: str, purpose: str) -> str | None:
        try:
            return await self._stoppable(ctx, call_role(self.d, ctx, member, prompt, purpose=purpose))
        except ConnectionFailure as exc:
            # nothing else can run before there is a plan: the mission waits for the reconciliation
            if (
                exc.uncertain
                and exc.operation is not None
                and await recovery.quarantine(
                    self.d,
                    organization_id=ctx.organization_id,
                    mission_id=mission_id,
                    op_key=exc.operation[0],
                    connection_id=exc.operation[1],
                    task_id=None,
                    code=str(exc.code).upper(),
                    message=exc.message,
                )
            ):
                return None
            await self._fail(ctx, "PLANNER_FAILED", f"{member.name}: {exc.message}")
            return None

    async def _store_plan(
        self,
        ctx: MissionCtx,
        m: Mission,
        tasks: list[PlanTask],
        warnings: list[str],
        replan: dict[str, Any] | None,
        parallel: int | None = None,
    ) -> None:
        revision = m.plan_revision + 1
        ids = {t.key: new_id("task") for t in tasks}
        generation = revision - 1
        events: list[tuple[str, dict[str, Any], str | None, str | None]] = []

        async def save(s: AsyncSession) -> None:
            now = await s.scalar(select(Mission.status).where(Mission.id == ctx.mission_id))
            if now == "paused" or now in TERMINAL:
                # Paused (or ended) while the planner was answering: nothing is stored. Resuming plans again, and the
                # planner's answer, already recorded under the same identity, is used again instead of asked anew.
                raise MissionHeld
            existing = {
                t.key: t.id for t in (await s.execute(select(Task).where(Task.mission_id == ctx.mission_id))).scalars()
            }
            base_pos = len(existing)
            for i, t in enumerate(tasks):
                s.add(
                    Task(
                        id=ids[t.key],
                        organization_id=ctx.organization_id,
                        mission_id=ctx.mission_id,
                        key=t.key,
                        title=t.title,
                        description=t.description,
                        role=t.role,
                        status="pending",
                        generation=generation,
                        position=base_pos + i,
                    )
                )
            await s.flush()
            lookup = {**existing, **ids}
            for t in tasks:
                for d in t.depends_on:
                    s.add(
                        TaskDependency(
                            task_id=ids[t.key], depends_on_task_id=lookup[d], organization_id=ctx.organization_id
                        )
                    )
            if replan and replan.get("task_id"):
                failed_id = replan["task_id"]
                failed = await s.get(Task, failed_id)
                assert failed is not None
                failed.status = "replaced"
                # whatever waited for the failed task now waits for its replacements
                dependents = (
                    (await s.execute(select(TaskDependency).where(TaskDependency.depends_on_task_id == failed_id)))
                    .scalars()
                    .all()
                )
                for dep in dependents:
                    await s.delete(dep)
                    for t in tasks:
                        s.add(
                            TaskDependency(
                                task_id=dep.task_id, depends_on_task_id=ids[t.key], organization_id=ctx.organization_id
                            )
                        )
            mm = await s.get(Mission, ctx.mission_id)
            assert mm is not None
            mm.plan = {
                "revision": revision,
                "parallel": parallel,
                "tasks": [{"id": t.key, "title": t.title, "role": t.role, "depends_on": t.depends_on} for t in tasks],
            }
            mm.plan_warnings, mm.plan_revision = warnings, revision

        for t in tasks:
            events.append(
                (
                    "task.created",
                    {
                        "task_id": ids[t.key],
                        "key": t.key,
                        "title": t.title,
                        "role": t.role,
                        "depends_on": list(t.depends_on),
                    },
                    None,
                    ids[t.key],
                )
            )
        events.append(
            (
                "plan.proposed",
                {"mission_id": ctx.mission_id, "task_count": len(tasks), "warnings": warnings, "revision": revision},
                ctx.manager.agent_id if ctx.manager else None,
                None,
            )
        )
        async with self.d.db.session() as s:
            plan_policy = await policies.policy_of(s, ctx.organization_id, "plan")
        auto = m.auto_approve_plan or plan_policy == policies.AUTO or bool(replan and replan.get("integration"))
        waiting = await readiness.not_ready(self.d, ctx.organization_id, m.team_id) if auto else []
        if waiting:  # nothing starts on half a team: the plan waits for the owner, who is told what to open
            auto = False
            warnings.append("Browser profiles not ready: " + "; ".join(waiting))
        if auto and ((m.state or {}).get("import") or {}).get("excluded"):
            auto = False  # the owner reads what was kept from the team before anything starts
            warnings.append("Files of the imported project were left out: read the list, then approve.")
        new_state = {k: v for k, v in (m.state or {}).items() if k not in ("replan", "replanned")}
        new_state["specs"] = {  # what the Task row has no column for: each task's files and acceptance criteria
            **(new_state.get("specs") or {}),
            **{
                ids[t.key]: {
                    "owns": t.owns,
                    "reads": t.reads,
                    "edits_tests": t.edits_tests,
                    "acceptance": t.acceptance,
                    "contracts": t.contracts,
                }
                for t in tasks
            },
        }
        if replan and replan.get(
            "task_id"
        ):  # kept until the owner decides: a rejected replacement plan is planned again as a replan
            new_state["replanned"] = {**replan, "revision": revision, "task_ids": list(ids.values())}
        if auto:
            events.append(
                ("plan.approved", {"mission_id": ctx.mission_id, "auto": True, "revision": revision}, None, None)
            )
        try:
            await mtx(
                self.d,
                ctx,
                extra=save,
                events=events,
                mission={
                    "status": "running" if auto else "awaiting_plan_approval",
                    "state": new_state,
                    "pause_reason": None,
                },
                run_status="running" if auto else "waiting_approval",
            )
        except MissionHeld:
            return

    # ------------------------------------------------------------------ execution
    async def _tasks_of(self, ctx: MissionCtx) -> list[Task]:
        async with self.d.db.session() as s:
            return list(
                (
                    await s.execute(select(Task).where(Task.mission_id == ctx.mission_id).order_by(Task.position))
                ).scalars()
            )

    async def _deps_of(self, ctx: MissionCtx) -> dict[str, list[str]]:
        async with self.d.db.session() as s:
            rows = (
                await s.execute(
                    select(TaskDependency).where(
                        TaskDependency.organization_id == ctx.organization_id,
                        TaskDependency.task_id.in_(select(Task.id).where(Task.mission_id == ctx.mission_id)),
                    )
                )
            ).scalars()
            out: dict[str, list[str]] = {}
            for r in rows:
                out.setdefault(r.task_id, []).append(r.depends_on_task_id)
            return out

    def _concurrency(self, ctx: MissionCtx, limits: dict[str, Any], plan: dict[str, Any] | None = None) -> int:
        """The manager's choice (``parallel`` in its plan), never above the team's ceilings or its worker count."""
        n = min(
            int(limits.get("max_concurrency", MAX_PARALLEL)),
            int(limits.get("max_workers", MAX_PARALLEL)),
            max(1, len(ctx.workers)),
            int((plan or {}).get("parallel") or MAX_PARALLEL),
        )
        return 1 if ctx.team_pattern == "sequential" or limits.get("sequential") else max(1, n)

    async def _execute(self, ctx: MissionCtx) -> None:
        started_mark = time.monotonic()
        m0 = await self._mission(ctx)
        if m0.started_at is None:
            await mtx(self.d, ctx, mission={"started_at": time.time()}, events=[("run.started", {}, None, None)])
        runner = TaskRunner(self.d, ctx)
        running: dict[str, asyncio.Task[None]] = {}
        began: dict[str, float] = {}
        load: dict[str, int] = {}
        try:
            while True:
                m = await self._mission(ctx)
                active = (
                    float((m.state or {}).get("active_s", 0.0)) + (time.monotonic() - started_mark) - ctx.excluded_s
                )
                if m.status not in recovery.RUNNING or ctx.mission_id in self._cancel_requested:
                    break
                if await emergency_engaged(self.d, ctx.organization_id):
                    await self._drain_for_stop(ctx, running, "emergency_stop")
                    await self._pause(ctx, "emergency_stop")
                    return
                if active > float(m.limits.get("timeout_s", 1800)):
                    await self._drain_for_stop(ctx, running, "timeout")
                    await self._fail(ctx, "MISSION_TIMEOUT", "The mission used up its time limit.")
                    return
                self._watchdog(ctx, running, began, float(m.limits.get("stall_s", 600)))
                tasks = await self._tasks_of(ctx)
                deps = await self._deps_of(ctx)
                by_id = {t.id: t for t in tasks}
                failed = [t for t in tasks if t.status == "failed"]
                unresolved = [t for t in tasks if t.status == "unresolved"]
                await self._show_blocked(ctx, m, bool(unresolved))
                ready = [
                    t
                    for t in tasks
                    if t.status == "pending"
                    and t.id not in running
                    and all(by_id[d].status == "completed" for d in deps.get(t.id, []) if d in by_id)
                ]
                limit = self._concurrency(ctx, m.limits, m.plan)
                if not failed:
                    for t in ready:
                        if len(running) >= limit:
                            break
                        began[t.id] = time.monotonic()
                        running[t.id] = asyncio.create_task(self._run_one(ctx, runner, t.id, load))
                if unresolved and await self._reconsider(ctx, m, tasks, deps, unresolved):
                    continue
                if not running:
                    if failed:
                        first = next((t for t in failed if (t.error or {}).get("uncertain")), failed[0])
                        if await self._maybe_replan(ctx, m, first):
                            return
                        return
                    if not ready:
                        if all(t.status in ("completed", "replaced", "cancelled") for t in tasks):
                            if await self._integration_failed(ctx, runner, m, tasks):
                                return
                            await mtx(
                                self.d,
                                ctx,
                                mission={"status": "aggregating", "state": {**(m.state or {}), "active_s": active}},
                            )
                            return
                        if unresolved:  # everything that can be done is done; only unknown outcomes are left
                            if await self._wait_for_recovery(ctx, tasks, active):
                                return
                            continue
                        await self._fail(
                            ctx, "DEADLOCK", "No task can run: some tasks wait for work that cannot finish."
                        )
                        return
                if running:
                    done, _ = await asyncio.wait(
                        list(running.values()), timeout=TICK_S, return_when=asyncio.FIRST_COMPLETED
                    )
                    for tid in [k for k, v in running.items() if v in done]:
                        finished = running.pop(tid)
                        exc = finished.exception()
                        if exc is not None and not isinstance(exc, asyncio.CancelledError):
                            # The mission is about to fail: no other worker may go on spending or opening pull
                            # requests after it. They are stopped and waited for before the failure is recorded.
                            for other in running.values():
                                other.cancel()
                            await asyncio.gather(*running.values(), return_exceptions=True)
                            running.clear()
                            raise exc
                else:
                    await asyncio.sleep(TICK_S)
            ctx.pausing = (await self._mission(ctx)).status == "paused"
            await self._drain_for_stop(ctx, running, "stop")
            ctx.pausing = False
            m = await self._mission(ctx)
            await self._save_active(ctx, started_mark)
            del m
        except asyncio.CancelledError:
            for pending_task in running.values():
                pending_task.cancel()
            raise

    async def _behind(self, ctx: MissionCtx, failed: Task) -> str:
        """Names the tasks that could not start because they wait, directly or not, for the failed one."""
        deps = await self._deps_of(ctx)
        stuck = {failed.id}
        while more := {t for t, needs in deps.items() if t not in stuck and stuck & set(needs)}:
            stuck |= more
        keys = sorted(t.key for t in await self._tasks_of(ctx) if t.id in stuck - {failed.id} and t.status == "pending")
        return f" Blocked behind it: {', '.join(keys)}." if keys else ""

    async def _show_blocked(self, ctx: MissionCtx, m: Mission, blocked: bool) -> None:
        want = "running_with_blocked_tasks" if blocked else "running"
        async with self.d.db.session() as s:
            ctx.doubtful_connections = await recovery.doubtful_connections(s, ctx.mission_id)
        if m.status == want:
            return

        async def upd(s: AsyncSession) -> None:
            row = await s.get(Mission, ctx.mission_id)
            if row is not None and row.status in recovery.RUNNING:  # never over a pause or a cancel
                row.status = want

        await mtx(self.d, ctx, extra=upd)

    async def _reconsider(
        self, ctx: MissionCtx, m: Mission, tasks: list[Task], deps: dict[str, list[str]], unresolved: list[Task]
    ) -> bool:
        """The manager looks once at each new unknown outcome: what is stuck behind it, and does it have to be?

        The only change it can make is to say that a waiting task does not need the unknown result, which removes that
        one dependency. It cannot add, repeat, replace or cancel anything, so no work and no external action can be
        duplicated this way, and the unknown task stays required for the mission to succeed. True: it looked."""
        seen: dict[str, Any] = dict((m.state or {}).get("reconsidered") or {})
        task = next((t for t in unresolved if str((t.error or {}).get("operation_id")) not in seen), None)
        if task is None:
            return False
        op_id = str((task.error or {}).get("operation_id"))
        behind: set[str] = set()
        grew = True
        while grew:
            more = {t.id for t in tasks if t.id not in behind and set(deps.get(t.id, [])) & (behind | {task.id})}
            grew = bool(more)
            behind |= more
        direct = {t.key: t for t in tasks if t.status == "pending" and task.id in deps.get(t.id, [])}
        reasons: dict[str, str] = {}
        manager = ctx.manager
        if direct and manager is not None and int(m.limits.get("recovery_replan", 1)) > 0:
            try:
                await require_permission(self.d, ctx, manager, "mission.plan")
                reply = await self._stoppable(
                    ctx,
                    call_role(
                        self.d,
                        ctx,
                        manager,
                        P.reconsider_prompt(
                            m.objective,
                            f"{task.key}: {task.title}",
                            [(t.key, t.title, t.description) for t in direct.values()],
                        ),
                        purpose=f"reconsider:{op_id}",
                    ),
                )
                for item in extract_json(reply).get("unblock", []):
                    key, reason = str(item.get("task", "")), str(item.get("reason", "")).strip()
                    if key in direct and reason:  # only a task that is really waiting, and only with a reason
                        reasons[key] = reason[:300]
            except EmergencyStopped:
                return True  # back to the top of the loop, which sees the stop and drains the running work
            except (ConnectionFailure, PermissionDenied, ValueError, AttributeError, TypeError):
                reasons = {}  # no usable answer: everything keeps waiting
        record = {
            "task": task.key,
            "blocked": sorted(t.key for t in tasks if t.id in behind),
            "unblocked": reasons,
        }

        async def apply(s: AsyncSession) -> None:
            row = await s.get(Mission, ctx.mission_id)
            if row is None:
                return
            for key in reasons:
                edge = await s.get(TaskDependency, (direct[key].id, task.id))
                if edge is not None:
                    await s.delete(edge)
                    await audit(
                        s,
                        ctx.organization_id,
                        "mission.dependency_removed",
                        agent_id=manager.agent_id if manager else None,
                        target_type="task",
                        target_id=direct[key].id,
                        details={"no_longer_waits_for": task.id, "reason": reasons[key]},
                    )
            row.state = {**(row.state or {}), "reconsidered": {**seen, op_id: record}}

        await mtx(
            self.d,
            ctx,
            extra=apply,
            events=[
                (
                    "mission.recovery",
                    {
                        "mission_id": ctx.mission_id,
                        "operation_id": op_id,
                        "decision": "plan_reconsidered",
                        "state": "waiting",
                    },
                    manager.agent_id if manager else None,
                    task.id,
                )
            ],
        )
        return True

    async def _wait_for_recovery(self, ctx: MissionCtx, seen: list[Task], active: float) -> bool:
        """Park the mission until the scheduler settles something. False when something changed in the meantime."""
        before = {t.id: t.status for t in seen}
        parked: list[bool] = []

        async def upd(s: AsyncSession) -> None:
            row = await s.get(Mission, ctx.mission_id)
            now = {
                t.id: t.status
                for t in (await s.execute(select(Task).where(Task.mission_id == ctx.mission_id))).scalars()
            }
            if row is None or row.status not in recovery.RUNNING or now != before:
                return
            row.status, row.state = "recovering", {**(row.state or {}), "active_s": active}
            await recovery.sync_status(s, row)
            run = await s.get(Run, ctx.run_id)
            if run is not None:
                run.status = "paused"
            parked.append(True)

        await mtx(self.d, ctx, extra=upd)
        return bool(parked)

    def _watchdog(
        self, ctx: MissionCtx, running: dict[str, asyncio.Task[None]], began: dict[str, float], stall_s: float
    ) -> None:
        """Heartbeat check: a task with no sign of life for ``stall_s`` is cancelled and goes back to the pool."""
        if ctx.human_waiting:
            return  # the team is waiting for the owner, not stuck
        now = time.monotonic()
        for task_id in list(running):
            if task_id in ctx.stop_reason or task_id not in ctx.live:
                continue
            last = max(began.get(task_id, now), ctx.activity.get(task_id, 0.0))
            if now - last > stall_s:
                log.warning("task stalled, taking it back", extra={"run_id": ctx.mission_id})
                ctx.stop_reason[task_id] = "stalled"
                ctx.live[task_id][1].cancel()

    async def _save_active(self, ctx: MissionCtx, started_mark: float) -> None:
        m = await self._mission(ctx)
        spent = float((m.state or {}).get("active_s", 0.0)) + (time.monotonic() - started_mark) - ctx.excluded_s
        await mtx(self.d, ctx, mission={"state": {**(m.state or {}), "active_s": spent}})

    async def _drain_for_stop(self, ctx: MissionCtx, running: dict[str, asyncio.Task[None]], reason: str) -> None:
        """Pause/cancel/emergency: running work is cancelled (or, for a pause, allowed to finish its current step)."""
        if reason in ("emergency_stop", "timeout"):
            for task_id, t in list(running.items()):
                ctx.stop_reason[task_id] = reason
                t.cancel()
        if running:
            await asyncio.gather(*running.values(), return_exceptions=True)
            running.clear()

    async def _run_one(self, ctx: MissionCtx, runner: TaskRunner, task_id: str, load: dict[str, int]) -> None:
        try:
            await runner.run(task_id, load)
        except asyncio.CancelledError:
            reason = ctx.stop_reason.pop(task_id, None)
            # At shutdown the task is left exactly as it is, as after a crash: recover() deals with it at startup.
            if reason is None and (ctx.mission_id in self._cancel_requested or self._shutting_down):
                raise
            await asyncio.shield(self._requeue(ctx, task_id, reason or "stopped"))

    async def _requeue(self, ctx: MissionCtx, task_id: str, reason: str) -> None:
        """A task stopped on purpose goes back to the pool; an agent stop also excludes that agent."""

        async def upd(s: AsyncSession) -> None:
            t = await s.get(Task, task_id)
            if t is None or t.status in ("completed", "cancelled"):
                return
            m = await s.get(Mission, ctx.mission_id)
            if m is not None:  # a call that was out comes back as the same request, never as a new one
                await recovery.resume_in_place(s, m, t, count_attempt=reason == "stalled")
            if reason == "agent_stop" and t.assigned_agent_id:
                t.excluded_agents = [*(t.excluded_agents or []), t.assigned_agent_id]
            keep = reason not in ("stalled", "agent_stop") and self.d.checkpoints.load(ctx.mission_id, task_id)
            t.status = "pending"
            if not keep:  # a saved session belongs to its worker: keep it for them
                t.assigned_agent_id = None

        async with self.d.db.session() as s:
            t = await s.get(Task, task_id)
            agent_id = t.assigned_agent_id if t else None
            attempt = t.attempts if t else 0
        await mtx(
            self.d,
            ctx,
            extra=upd,
            events=[
                (
                    "task.failed",
                    {
                        "task_id": task_id,
                        "code": reason.upper(),
                        "message": f"The task was stopped ({reason}).",
                        "attempt": attempt,
                        "will_retry": True,
                    },
                    agent_id,
                    task_id,
                )
            ],
        )
        # a stopped attempt does not count against the retry budget
        async with self.d.db.session() as s:
            t2 = await s.get(Task, task_id)
            if t2 is not None and t2.attempts > 0 and t2.status == "pending" and reason != "stalled":
                t2.attempts -= 1
                await s.commit()

    async def _integration_failed(self, ctx: MissionCtx, runner: TaskRunner, m: Mission, tasks: list[Task]) -> bool:
        """After the last merge, run the required checks on main as a whole. When the parts do not work together the
        manager is asked to plan the missing work (while replans are left). True: the mission goes on to plan."""
        done = [t for t in tasks if t.status == "completed"]
        if not done:
            return False
        last = done[-1]
        report = await runner.integration_check()
        if report is None:
            return False
        used = int((m.state or {}).get("integration_replans", 0))
        if used >= int(m.limits.get("max_integration_replans", 2)) or ctx.manager is None:
            # Stop in a clear state that asks the owner: the reason is kept with the mission; resuming starts the
            # count again.
            failure = {"report": report[:4000], "replans": used, "at": time.time()}
            await mtx(
                self.d,
                ctx,
                mission={
                    "status": "paused",
                    "pause_reason": "integration_failed",
                    "state": {**(m.state or {}), "integration_failure": failure},
                },
                run_status="paused",
                events=[("run.paused", {"reason": "integration_failed"}, None, None)],
            )
            return True
        await mtx(
            self.d,
            ctx,
            mission={
                "status": "planning",
                "replans": m.replans + 1,
                "state": {
                    **(m.state or {}),
                    "replan": {"integration": report[:4000]},
                    "integration_replans": used + 1,
                },
            },
            events=[
                (
                    "agent.delegated",
                    {
                        "task_id": last.id,
                        "from_agent_id": ctx.manager.agent_id,
                        "to_agent_id": ctx.manager.agent_id,
                        "role": "integration",
                    },
                    ctx.manager.agent_id,
                    last.id,
                )
            ],
        )
        return True

    async def _maybe_replan(self, ctx: MissionCtx, m: Mission, failed: Task) -> bool:
        if (failed.error or {}).get("uncertain"):  # a new plan would redo the work through somebody else
            await self._fail(
                ctx,
                "OUTCOME_UNKNOWN",
                f"Task {failed.key} may or may not have been carried out: {(failed.error or {}).get('message', '')} "
                "Nothing was tried again. Check the external operation and decide.",
            )
            return True
        if m.replans >= int(m.limits.get("max_replans", 1)):
            await self._fail(
                ctx,
                "TASK_FAILED",
                f"Task {failed.key} failed and the replan limit was reached: {(failed.error or {}).get('message', '')}"
                f"{await self._behind(ctx, failed)}",
            )
            return True
        await mtx(
            self.d,
            ctx,
            mission={
                "status": "planning",
                "replans": m.replans + 1,
                "state": {
                    **(m.state or {}),
                    "replan": {"task_id": failed.id, "leader_note": ctx.leader_notes.get(failed.id, "")},
                },
            },
            events=[
                (
                    "agent.delegated",
                    {
                        "task_id": failed.id,
                        "from_agent_id": ctx.manager.agent_id if ctx.manager else "",
                        "to_agent_id": ctx.manager.agent_id if ctx.manager else "",
                        "role": "replan",
                    },
                    ctx.manager.agent_id if ctx.manager else None,
                    failed.id,
                )
            ],
        )
        return True

    # ------------------------------------------------------------------ team leaders
    async def _squad_reports(self, ctx: MissionCtx, m: Mission, tasks: list[Task], results: list[str]) -> list[str]:
        """Each leader hands the general manager ONE report for its team; the manager then sees those instead of the
        raw task lines of that team. A leader that cannot be reached is replaced by a plain, honest tally."""
        live = [t for t in tasks if t.status != "replaced"]
        reports: dict[str, str] = dict((m.state or {}).get("squad_reports") or {})
        for leader in ctx.leaders:
            ids = set(ctx.squads.get(leader.agent_id, []))
            mine = [t for t in live if t.assigned_agent_id in ids]
            if not mine or ctx.manager is None:
                continue
            try:
                await require_permission(self.d, ctx, leader, "report.submit")
            except PermissionDenied:
                continue  # refused and audited; the manager then sees this team's plain task lines
            lines = [f"{t.key}: {t.title} — {t.status}" for t in mine]
            text = ""
            with contextlib.suppress(ConnectionFailure):
                text = (
                    await self._stoppable(
                        ctx,
                        call_role(
                            self.d,
                            ctx,
                            leader,
                            P.squad_report_prompt(m.objective, lines),
                            purpose=f"squad:{leader.agent_id}",
                        ),
                    )
                ).strip()
            text = (text or "; ".join(lines))[:2000]
            reports[leader.agent_id] = text
            done = sum(1 for t in mine if t.status == "completed")
            await post_message(
                self.d,
                ctx,
                kind="direct",
                sender=leader.agent_id,
                recipient=ctx.manager.agent_id,
                content=f"REPORT: {text}"[:8000],
                dedup_key=f"squadreport:{ctx.mission_id}:{leader.agent_id}",
                delivered=True,
            )
            await mtx(
                self.d,
                ctx,
                events=[
                    (
                        "squad.report",
                        {
                            "mission_id": ctx.mission_id,
                            "leader_agent_id": leader.agent_id,
                            "team_id": ctx.team_id,
                            "completed": done,
                            "failed": sum(1 for t in mine if t.status == "failed"),
                            "report": text[:1500],
                        },
                        leader.agent_id,
                        None,
                    )
                ],
            )
            led = {t.key for t in mine}
            results = [r for r in results if r.split(":", 1)[0] not in led]
            results.append(f"Team report from {leader.name}: {text}")
        if reports:
            await mtx(self.d, ctx, mission={"state": {**(m.state or {}), "squad_reports": reports}})
        return results

    # ------------------------------------------------------------------ summary
    async def _unconfirmed(self, ctx: MissionCtx) -> int:
        """Requests of this mission nobody knows the outcome of and that may have changed something outside (asking a
        stateless model changes nothing). No task depends on them, or it would not be done."""
        async with self.d.db.session() as s:
            return int(
                (
                    await s.execute(
                        select(func.count())
                        .select_from(ExternalOperation)
                        .where(
                            ExternalOperation.mission_id == ctx.mission_id,
                            ExternalOperation.status.in_(("started", "unknown")),
                            ExternalOperation.idempotency != "stateless",
                        )
                    )
                ).scalar_one()
            )

    async def _aggregate(self, ctx: MissionCtx, m: Mission) -> None:
        tasks = await self._tasks_of(ctx)
        results = [f"{t.key}: {t.title}" for t in tasks if t.status == "completed"]
        results = await self._squad_reports(ctx, m, tasks, results)
        summary = f"{len(results)} task(s) completed: " + "; ".join(results)
        can_summarize = True
        if ctx.manager is not None:
            try:
                await require_permission(self.d, ctx, ctx.manager, "mission.summarize")
            except PermissionDenied:
                can_summarize = False  # refused and audited; the plain summary above is used
        if ctx.manager is not None and can_summarize:
            with contextlib.suppress(ConnectionFailure):  # otherwise the deterministic summary above is used
                reply = await self._stoppable(
                    ctx,
                    call_role(self.d, ctx, ctx.manager, P.aggregator_prompt(m.objective, results), purpose="aggregate"),
                )
                summary = reply or summary
        simulated = [t for t in tasks if t.status == "completed" and t.assigned_agent_id in ctx.mock_agents]
        if simulated or (ctx.manager is not None and ctx.manager.agent_id in ctx.mock_agents):
            summary += (
                f"\n\nNote: {len(simulated)} of {len(results)} task(s) were done by a built-in demo model (a script, "
                "not a real AI)"
                + (
                    "; the planner is a demo model too"
                    if ctx.manager and ctx.manager.agent_id in ctx.mock_agents
                    else ""
                )
                + "."
            )
        unconfirmed = await self._unconfirmed(ctx)
        status = "completed_with_warnings" if unconfirmed else "completed"
        if unconfirmed:  # optional requests only (a briefing, a summary): said plainly, never hidden
            summary += (
                f"\n\nWarning: the outcome of {unconfirmed} optional request(s) is unknown. No task depends on them; "
                "see External operations."
            )
        if ctx.manager:  # announce before the run is closed, so nothing follows run.completed
            await post_message(
                self.d,
                ctx,
                kind="broadcast",
                sender=ctx.manager.agent_id,
                recipient=None,
                content=f"Mission finished: {summary[:300]}",
            )
        await mtx(
            self.d,
            ctx,
            mission={"status": status, "summary": summary, "finished_at": time.time()},
            extra=lambda s: recovery.close_all(s, ctx.mission_id, "mission_completed"),
            run_status="completed",
            output=summary,
            finished=True,
            events=[("run.completed", {"output_chars": len(summary), "steps": len(results)}, None, None)],
        )
        self.d.checkpoints.drop_mission(ctx.mission_id)
        await mission_chat.post_report(self.d.db, ctx.mission_id)

    # ------------------------------------------------------------------ restart recovery
    async def recover(self, *, auto_resume: bool = True) -> int:
        """After a restart: interrupted work is put back in the pool and, by default, continues on its own.

        Tasks that were running go back to pending, approvals nobody can answer any more expire, and every mission
        that was active (or paused only by an earlier restart) is started again. With ``auto_resume=False`` they are
        paused instead and wait for the owner.
        """
        from app.events.store import append_event

        resume: list[str] = []
        n = 0
        async with self.d.db.session() as s:
            ms = (
                (
                    await s.execute(
                        select(Mission).where(
                            (Mission.status.in_(("planning", "aggregating", *recovery.RUNNING)))
                            # waiting for an outcome: the scheduler takes it from the database, unless the owner
                            # wants nothing to continue on its own
                            | (Mission.status.in_(() if auto_resume else ("recovering",)))
                            | ((Mission.status == "paused") & (Mission.pause_reason == "worker_restart"))
                        )
                    )
                )
                .scalars()
                .all()
            )
            for m in ms:
                was_active = m.status != "paused"
                run = await s.get(Run, m.run_id) if m.run_id else None
                if auto_resume:
                    if run is not None and run.status == "paused":
                        run.status = "running"
                    if m.status == "paused":
                        m.status, m.pause_reason = "running" if (m.plan or {}) else "planning", None
                        if m.run_id:
                            await append_event(
                                s,
                                organization_id=m.organization_id,
                                event_type="run.resumed",
                                run_id=m.run_id,
                                source_runtime="software_team",
                                payload={"resend": False},
                            )
                    resume.append(m.id)
                elif was_active:
                    m.status, m.pause_reason = "paused", "worker_restart"
                    if run is not None:
                        run.status = "paused"
                    if m.run_id:
                        await append_event(
                            s,
                            organization_id=m.organization_id,
                            event_type="run.paused",
                            run_id=m.run_id,
                            source_runtime="software_team",
                            payload={"reason": "worker_restart"},
                        )
                for t in (
                    await s.execute(
                        select(Task).where(Task.mission_id == m.id, Task.status.in_(("running", "assigned")))
                    )
                ).scalars():
                    agent_id = t.assigned_agent_id
                    if await recovery.resume_in_place(s, m, t, count_attempt=True):
                        decision = "continue_interrupted_call"
                    elif self.d.checkpoints.take_resume(m.id, t.id, t.attempts):
                        t.attempts = max(0, t.attempts - 1)  # same attempt, same worker: the session continues
                        decision = "continue_session"
                    else:
                        t.assigned_agent_id = None
                        decision = "give_out_again"
                    t.status = "pending"
                    await audit(
                        s,
                        m.organization_id,
                        "recovery.task",
                        agent_id=agent_id,
                        target_type="mission",
                        target_id=m.id,
                        details={"task_id": t.id, "decision": decision, "auto_resume": auto_resume},
                    )
                if m.run_id:
                    for a in (
                        await s.execute(
                            select(Approval).where(Approval.run_id == m.run_id, Approval.status == "pending")
                        )
                    ).scalars():
                        a.status = "expired"
                n += 1
            await s.commit()
        for mid in resume:
            self.kick(mid)
        return n
