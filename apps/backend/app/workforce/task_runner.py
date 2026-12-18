"""One task from assignment to merge: worker -> branch -> pull request -> review -> approval -> merge."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import time
from collections import Counter
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connections import limits
from app.connections.base import ConnectionFailure
from app.core import retry_policy
from app.core.ids import new_id
from app.core.redact import adds_secret, new_secrets
from app.db.models import Agent, Approval, Mission, ProviderConnection, PullRequest, Review, Task, TaskDependency
from app.runtimes.context import RunCtx
from app.runtimes.tooling import run_tool_call
from app.sandbox.manager import RunRef
from app.services import external_ops as ext
from app.services import policies
from app.services.audit import audit
from app.services.quality import Quality, get_quality
from app.software_team.gitrepo import GitError, MergeConflict, PathConflict, UnsafePath, validate_files

from . import briefing, recall, recovery, session, verify
from . import prompts as P
from .context import (
    Member,
    MissionCtx,
    PermissionDenied,
    WorkforceDeps,
    ack_messages,
    call_role,
    current_spec,
    load_member_spec,
    mtx,
    post_message,
    require_permission,
)
from .plan import extract_json, lenient_worker_json
from .reply import ReplyError, check_ownership, looks_like_blocks, parse_file_reply, restore_blank_lines

SOURCE_ERRORS = {"no_connection": "NO_CONNECTION"}


log = logging.getLogger("nexus.workforce")


# Why an attempt failed decides what happens next (the General Manager's recovery rule):
#   permanent: retrying cannot help (no such worker, owner refused, merging switched off): stop at once
#   quality:   the worker answered but the result was not good enough: try again at once, with the feedback
#   provider:  the connection or the model could not answer: try again after a growing wait (back-off)
#   unknown:   anything else: treated like provider (wait, then try again)
PERMANENT_CODES = (
    frozenset({"NO_WORKER", "NO_REVIEWER", "MERGE_DISABLED", "MERGE_REJECTED", "PERMISSION_DENIED"})
    | frozenset(
        {
            "OUTCOME_UNKNOWN",
            "RESULT_UNAVAILABLE",
            "OPERATION_CONFLICT",
        }  # a person has to look: another attempt cannot settle it
    )
    | frozenset({"EMPTY_MODEL_RESPONSE"})
)  # the model finished with nothing: asking again is not done on its own
QUALITY_CODES = frozenset(
    {
        "BAD_WORKER_OUTPUT",
        "EMPTY_CHANGE",
        "CHANGES_REQUESTED",
        "CHECK_REFUSED",
        "SESSION_INCOMPLETE",
        "LOOP_DETECTED",
        "SECRET_IN_CHANGE",
    }
)


def failure_class(code: str, *, retry: bool = True, from_connection: bool = False) -> str:
    if not retry or code in PERMANENT_CODES:
        return "permanent"
    if code in QUALITY_CODES:
        return "quality"
    return "provider" if from_connection else "unknown"


def backoff_s(limits: dict[str, Any], attempt: int) -> float:
    """Seconds to wait before attempt number ``attempt + 1``: base, 2x base, 4x base ... up to the cap."""
    base = float(limits.get("retry_backoff_s", 1.0))
    cap = float(limits.get("retry_backoff_max_s", 30))
    return float(min(cap, base * (2 ** max(0, attempt - 1))))


class _Held(Exception):
    """The owner paused the mission: nothing further is given out."""


class AttemptFailed(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        feedback: str | None = None,
        retry: bool = True,
        from_connection: bool = False,
        uncertain: bool = False,
    ) -> None:
        super().__init__(message)
        # uncertain: a request may have been carried out. Nothing is tried again without the owner.
        retry = retry and not uncertain
        self.code, self.message, self.feedback, self.retry = code, message, feedback, retry
        self.uncertain = uncertain
        self.klass = failure_class(code, retry=retry, from_connection=from_connection)


@dataclass
class Verdict:
    verdict: str  # approve | request_changes
    summary: str
    comments: list[str]


def parse_verdict(text: str) -> Verdict:
    data = extract_json(text)
    if not isinstance(data, dict) or data.get("verdict") not in ("approve", "request_changes"):
        raise ValueError("verdict must be approve or request_changes")
    comments = data.get("comments") or []
    named = str(data.get("summary") or "").strip() or (
        isinstance(comments, list) and any(str(c).strip() for c in comments)
    )
    if data["verdict"] == "request_changes" and not named:
        raise ValueError("a request for changes must say what is wrong")
    return Verdict(
        str(data["verdict"]),
        str(data.get("summary") or "")[:2000],
        [str(c)[:500] for c in comments][:20] if isinstance(comments, list) else [],
    )


# platform tools that read NEXUS's own data or act through the ledger; the file tools are the session's own
PLATFORM_TOOLS = frozenset(
    {"calculator", "current_time", "http_get", "knowledge_search", "memory_search", "memory_save", "browser_read"}
)


class TaskRunner:
    def __init__(self, deps: WorkforceDeps, ctx: MissionCtx) -> None:
        self.d, self.c = deps, ctx

    # ------------------------------------------------------------------ helpers
    async def _task(self, task_id: str) -> Task:
        async with self.d.db.session() as s:
            t = await s.get(Task, task_id)
            assert t is not None
            return t

    async def _limits(self) -> dict[str, Any]:
        async with self.d.db.session() as s:
            m = await s.get(Mission, self.c.mission_id)
            assert m is not None
            return dict(m.limits)

    async def _directives(self) -> str:
        from app.db.models import AgentMessage

        async with self.d.db.session() as s:
            rows = (
                (
                    await s.execute(
                        select(AgentMessage.content)
                        .where(AgentMessage.mission_id == self.c.mission_id, AgentMessage.sender_user_id.is_not(None))
                        .order_by(AgentMessage.created_at.desc())
                        .limit(5)
                    )
                )
                .scalars()
                .all()
            )
        return " | ".join(reversed([r[:300] for r in rows]))

    async def _wait_human(self, approval_id: str) -> Approval:
        t0 = time.monotonic()
        self.c.human_waiting += 1
        try:
            return await self.d.approvals.wait(approval_id)
        finally:
            self.c.human_waiting -= 1
            self.c.excluded_s += time.monotonic() - t0  # waiting for the owner does not use up the mission's time

    # ------------------------------------------------------------------ assignment
    @staticmethod
    def _n(task: Task, attempt: int) -> str:
        """The invocation number inside a purpose: an owner restart makes every call of the new run a new identity."""
        return str(attempt) if not task.restarts else f"x{task.restarts}.{attempt}"

    def _eligible(self, task: Task, exhausted: frozenset[str]) -> list[Member]:
        return [
            m
            for m in self.c.workers
            if m.enabled
            and m.agent_id not in exhausted
            and m.agent_id not in (task.excluded_agents or [])
            and not (self.c.require_real and m.agent_id in self.c.mock_agents)
            and (m.role == task.role or task.role in m.capabilities)
        ]

    def _retry_decision(
        self,
        task: Task,
        worker: Member,
        klass: str,
        attempt: int,
        max_attempts: int,
        used: dict[str, int],
        limits: dict[str, Any],
    ) -> tuple[bool, float]:
        """(stop, seconds to wait). The mission's limits always win; the agent's own policy can only be stricter."""
        policy = retry_policy.effective(worker.spec.get("retry_policy"), limits)
        if klass == "permanent" or attempt >= max_attempts or not policy.allows(klass):
            return True, 0.0
        left = [
            m
            for m in self._eligible(task, frozenset())
            if used.get(m.agent_id, 0) < 1 + retry_policy.effective(m.spec.get("retry_policy"), limits).max_retries
        ]
        if not left and not self.c.temporary:
            return True, 0.0  # everybody who could do it has used the retries their own policy allows
        if klass == "quality":
            return False, 0.05
        n = max(1, used.get(worker.agent_id, 1))
        return False, float(min(policy.backoff_max_s, policy.backoff_s * (2 ** (n - 1))))

    async def pick_agent(
        self,
        task: Task,
        load: dict[str, int],
        tried: frozenset[str] = frozenset(),
        exhausted: frozenset[str] = frozenset(),
    ) -> Member:
        """``tried``: workers that already failed this task. A retry goes to somebody else when somebody else exists.
        ``exhausted``: workers that have used all the retries their own policy allows for this task."""
        preferred = next(
            (
                m
                for m in self.c.workers
                if m.agent_id == task.assigned_agent_id
                and m.enabled
                and m.agent_id not in tried
                and m.agent_id not in exhausted
            ),
            None,
        )
        if preferred is not None:  # the owner reassigned this task to a specific agent
            return preferred
        eligible = self._eligible(task, exhausted)
        fresh = [m for m in eligible if m.agent_id not in tried]
        if not fresh and self.c.temporary:  # everybody on the mission team failed it (or none fits): look for one more
            recruit = await self._recruit(task)
            if recruit is not None:
                fresh = [recruit]
        if fresh:
            eligible = fresh
        if not eligible:
            raise AttemptFailed("NO_WORKER", f"No available worker for the role {task.role!r}.", retry=False)
        if self.c.team_pattern == "selector" and len(eligible) > 1 and self.c.manager is not None:
            try:
                reply = await call_role(
                    self.d,
                    self.c,
                    self.c.manager,
                    P.selector_prompt(task.title, [(m.agent_id, m.name, m.role) for m in eligible]),
                    task_id=task.id,
                    purpose=f"select:{task.id}:{self._n(task, task.attempts + 1)}",
                )
                chosen = str(extract_json(reply).get("agent_id", ""))
                pick = next((m for m in eligible if m.agent_id == chosen), None)
                if pick:
                    return pick
            except (ConnectionFailure, ValueError, AttributeError):
                pass  # fall back to the rule below
        doubt = self.c.doubtful_connections
        # A connection serves one request at a time: two agents on the same one only queue behind each other.
        busy: Counter[str] = Counter()
        for other in self.c.workers:
            busy[str(other.spec.get("connection_id"))] += load.get(other.agent_id, 0)
        return min(
            eligible,
            key=lambda m: (
                str(m.spec.get("connection_id")) in doubt,
                busy[str(m.spec.get("connection_id"))],
                load.get(m.agent_id, 0),
                self.c.workers.index(m),
            ),
        )

    async def _recruit(self, task: Task) -> Member | None:
        """No worker is left for this task's role (they failed or were excluded): add one more registered, available
        agent that really matches, or None. Registered capabilities only; a skill nobody has is never assumed."""
        from app.workforce import formation as F

        async with self.d.db.session() as s:
            pool = await F.load_pool(s, self.c.organization_id, home_team_id="")
        taken = {m.agent_id for m in self.c.members} | set(task.excluded_agents or [])
        need = F.Need(task.role, [], 1)
        analysis = F.Analysis("simple", [need])
        sel = F.select_workers(analysis, pool, max_workers=1, exclude=taken)
        if not sel.picks:
            return None
        pick = sel.picks[0]
        async with self.d.db.session() as s:
            agent = await s.get(Agent, pick.agent_id)
            if agent is None:
                return None
            await F.add_member(s, self.c.team_id, self.c.organization_id, pick)
            member = Member(
                agent.id,
                agent.name,
                pick.role,
                list(pick.capabilities),
                agent.enabled,
                await load_member_spec(s, agent),
                agent.avatar_color,
            )
            await s.commit()
        self.c.members.append(member)
        await mtx(
            self.d,
            self.c,
            events=[
                (
                    "team.worker_recruited",
                    {
                        "mission_id": self.c.mission_id,
                        "team_id": self.c.team_id,
                        "agent_id": member.agent_id,
                        "role": member.role,
                        "reason": f"no worker left for {task.role}",
                    },
                    member.agent_id,
                    task.id,
                )
            ],
        )
        return member

    # ------------------------------------------------------------------ the attempts loop
    async def run(self, task_id: str, load: dict[str, int]) -> None:
        limits = await self._limits()
        max_attempts = 1 + int(limits.get("max_retries", 2))
        tried: set[str] = set()
        used: dict[str, int] = {}  # attempts each worker has made at this task
        while True:
            task = await self._task(task_id)
            if task.attempts >= max_attempts and await self._pr_approved(task_id) is None:
                break  # (a change already reviewed and approved only waits for its merge: that never runs out)
            attempt = task.attempts + 1
            manager = self.c.manager
            if manager is not None:
                try:
                    await self._need(manager, "task.delegate", task)
                except AttemptFailed as f:
                    await self._fail(task, f, attempt, final=True)
                    return
            # No await may come between choosing a worker and counting the task against it: tasks that start together
            # would all see the same worker as free.
            try:
                exhausted = frozenset(
                    a for a, n in used.items() if n >= 1 + retry_policy.effective(self._spec_of(a), limits).max_retries
                )
                worker = await self.pick_agent(task, load, frozenset(tried), exhausted)
            except AttemptFailed as f:
                await self._fail(task, f, attempt, final=True)
                return
            used[worker.agent_id] = used.get(worker.agent_id, 0) + 1
            load[worker.agent_id] = load.get(worker.agent_id, 0) + 1
            self.c.live[task_id] = (worker.agent_id, asyncio.current_task())  # type: ignore[assignment]

            async def start(s: AsyncSession, w: Member = worker, a: int = attempt) -> None:
                # Looked at inside the assigning transaction: the engine may have read the mission before the pause.
                status = await s.scalar(select(Mission.status).where(Mission.id == self.c.mission_id))
                if status == "paused":
                    raise _Held
                t = await s.get(Task, task_id)
                assert t is not None
                t.status, t.assigned_agent_id, t.attempts, t.started_at = (
                    "running",
                    w.agent_id,
                    a,
                    t.started_at or time.time(),
                )

            events: list[tuple[str, dict[str, Any], str | None, str | None]] = [
                (
                    "task.assigned",
                    {"task_id": task_id, "agent_id": worker.agent_id, "agent_name": worker.name, "role": task.role},
                    worker.agent_id,
                    task_id,
                ),
                ("task.started", {"task_id": task_id, "attempt": attempt}, worker.agent_id, task_id),
            ]
            if manager:
                events.insert(
                    1,
                    (
                        "agent.delegated",
                        {
                            "task_id": task_id,
                            "from_agent_id": manager.agent_id,
                            "to_agent_id": worker.agent_id,
                            "role": task.role,
                        },
                        manager.agent_id,
                        task_id,
                    ),
                )
            try:
                await mtx(self.d, self.c, extra=start, events=events)
            except _Held:
                load[worker.agent_id] -= 1
                used[worker.agent_id] -= 1
                self.c.live.pop(task_id, None)
                return  # the task stays as it is; resuming the mission starts it
            if manager:
                await post_message(
                    self.d,
                    self.c,
                    kind="direct",
                    sender=manager.agent_id,
                    recipient=worker.agent_id,
                    content=f"Task {task.key}: {task.title}",
                    dedup_key=f"assign:{task_id}:{attempt}",
                    delivered=True,
                )
            await self._brief(worker, task, attempt)
            set_aside = False
            try:
                pr_number = await self._attempt(task, worker, attempt, limits)
            except AttemptFailed as f:
                self.d.checkpoints.drop(self.c.mission_id, task.id)  # the next attempt starts afresh
                tried.add(worker.agent_id)
                await self._report(worker, task, attempt, f"FAILED ({f.code}): {f.message}")
                stop, wait = self._retry_decision(
                    task, worker, "permanent" if not f.retry else f.klass, attempt, max_attempts, used, limits
                )
                await self._fail(await self._task(task_id), f, attempt, final=stop)
                if stop:
                    await self._ask_support(task, worker, tried, f.code, f.message)
                    return
                await asyncio.sleep(wait)
                continue
            except ConnectionFailure as exc:
                if exc.uncertain and exc.operation is not None:
                    # Only this task waits for the outcome; the rest of the mission goes on (workforce/recovery.py).
                    set_aside = await recovery.quarantine(
                        self.d,
                        organization_id=self.c.organization_id,
                        mission_id=self.c.mission_id,
                        op_key=exc.operation[0],
                        connection_id=exc.operation[1],
                        task_id=task_id,
                        code=str(exc.code).upper(),
                        message=exc.message,
                    )
                    if set_aside:
                        return
                tried.add(worker.agent_id)
                failure = AttemptFailed(
                    str(exc.code).upper(), exc.message, from_connection=True, uncertain=exc.uncertain
                )
                await self._report(worker, task, attempt, f"FAILED ({failure.code}): {failure.message}")
                stop, wait = self._retry_decision(task, worker, failure.klass, attempt, max_attempts, used, limits)
                await self._fail(await self._task(task_id), failure, attempt, final=stop)
                if stop:
                    await self._ask_support(task, worker, tried, failure.code, failure.message)
                    return
                await asyncio.sleep(wait)
                continue
            finally:
                load[worker.agent_id] = max(0, load.get(worker.agent_id, 1) - 1)
                self.c.live.pop(task_id, None)
                # the attempt has used (or given up on) its answer: a later attempt with this key is a new request.
                # Not when the task was set aside: the same attempt comes back and needs the same answer.
                if not set_aside:
                    await ext.settle(
                        self.d.db,
                        organization_id=self.c.organization_id,
                        key=f"model:{self.c.mission_id}:{task_id}:{self._n(task, attempt)}",
                    )

            async def done(s: AsyncSession) -> None:
                t = await s.get(Task, task_id)
                assert t is not None
                t.status, t.error, t.finished_at = "completed", None, time.time()

            await mtx(
                self.d,
                self.c,
                extra=done,
                events=[("task.completed", {"task_id": task_id, "pr_number": pr_number}, worker.agent_id, task_id)],
            )
            await self._report(worker, task, attempt, f"DONE: PR #{pr_number} reviewed, approved and merged")
            return
        # attempts exhausted without a success
        task = await self._task(task_id)
        await self._mark_failed(task_id)

    def _spec_of(self, agent_id: str) -> Any:
        m = next((x for x in self.c.members if x.agent_id == agent_id), None)
        return m.spec.get("retry_policy") if m else None

    async def _need(self, member: Member, permission: str, task: Task | None = None) -> None:
        """The backend's permission check for one action. A refusal is permanent: asking again changes nothing."""
        try:
            await require_permission(self.d, self.c, member, permission, task_id=task.id if task else None)
        except PermissionDenied as exc:
            raise AttemptFailed("PERMISSION_DENIED", exc.message, retry=False) from exc

    async def _brief(self, worker: Member, task: Task, attempt: int) -> None:
        """The worker's team leader (when it has one) turns the task into a directive for this specialist."""
        leader = self.c.leader_of(worker.agent_id)
        self.c.directives.pop(task.id, None)
        if leader is None:
            return
        try:
            await self._need(leader, "task.brief", task)
        except AttemptFailed:
            return  # refused and audited; the worker simply works from the task itself
        skills = [str(x) for x in (worker.spec.get("skills") or [])]
        try:
            text = await call_role(
                self.d,
                self.c,
                leader,
                P.lead_brief_prompt(
                    await self._objective(), task.key, task.title, task.description, worker.name, worker.role, skills
                ),
                task_id=task.id,
                purpose=f"brief:{task.id}:{self._n(task, attempt)}",
            )
        except ConnectionFailure:
            return  # the worker still has the task itself; a silent leader does not block the work
        text = text.strip()[:1200]
        if not text:
            return
        self.c.directives[task.id] = text
        await mtx(
            self.d,
            self.c,
            events=[
                (
                    "agent.delegated",
                    {
                        "task_id": task.id,
                        "from_agent_id": leader.agent_id,
                        "to_agent_id": worker.agent_id,
                        "role": task.role,
                    },
                    leader.agent_id,
                    task.id,
                )
            ],
        )
        await post_message(
            self.d,
            self.c,
            kind="direct",
            sender=leader.agent_id,
            recipient=worker.agent_id,
            content=text,
            dedup_key=f"brief:{task.id}:{attempt}",
            delivered=True,
        )

    async def _ask_support(self, task: Task, worker: Member, tried: set[str], code: str, message: str) -> None:
        """A task failed for good: its team leader explains it to the general manager and asks for support. The
        assessment goes into the replan, so the manager decides with the leader's diagnosis in front of it."""
        leader, manager = self.c.leader_of(worker.agent_id), self.c.manager
        if leader is None or manager is None:
            return
        try:
            await self._need(leader, "support.request", task)
        except AttemptFailed:
            return
        names = [m.name for m in self.c.members if m.agent_id in tried]
        text = ""
        with contextlib.suppress(ConnectionFailure):
            text = (
                await call_role(
                    self.d,
                    self.c,
                    leader,
                    P.lead_support_prompt(await self._objective(), task.key, task.title, code, message, names),
                    task_id=task.id,
                    purpose=f"support:{task.id}:{self._n(task, task.attempts)}",
                )
            ).strip()
        text = (text or f"Task {task.key} failed ({code}): {message}")[:1500]
        self.c.leader_notes[task.id] = text
        await mtx(
            self.d,
            self.c,
            events=[
                (
                    "team.support_requested",
                    {
                        "mission_id": self.c.mission_id,
                        "task_id": task.id,
                        "from_agent_id": leader.agent_id,
                        "to_agent_id": manager.agent_id,
                        "reason": text[:500],
                    },
                    leader.agent_id,
                    task.id,
                )
            ],
        )
        await post_message(
            self.d,
            self.c,
            kind="direct",
            sender=leader.agent_id,
            recipient=manager.agent_id,
            content=f"SUPPORT NEEDED: {text}"[:8000],
            dedup_key=f"support:{task.id}",
        )

    async def _report(self, worker: Member, task: Task, attempt: int, text: str) -> None:
        """The worker reports the outcome of an attempt to the manager; the assignment is then acknowledged."""
        manager = self.c.manager
        try:
            if manager is not None:
                await post_message(
                    self.d,
                    self.c,
                    kind="direct",
                    sender=worker.agent_id,
                    recipient=manager.agent_id,
                    content=f"Task {task.key} attempt {attempt}: {text}"[:2000],
                    dedup_key=f"report:{task.id}:{attempt}",
                    delivered=True,
                )
            await ack_messages(self.d, self.c, f"assign:{task.id}:{attempt}")
        except Exception:  # a lost report must never fail the task itself
            log.exception("could not record the worker's report", extra={"run_id": self.c.mission_id})

    async def _fail(self, task: Task, f: AttemptFailed, attempt: int, *, final: bool) -> None:
        async def upd(s: AsyncSession) -> None:
            t = await s.get(Task, task.id)
            assert t is not None
            t.error = {"code": f.code, "message": f.message, **({"uncertain": True} if f.uncertain else {})}
            t.feedback = f.feedback
            t.status = "failed" if final else "pending"
            if final:
                t.finished_at = time.time()

        await mtx(
            self.d,
            self.c,
            extra=upd,
            events=[
                (
                    "task.failed",
                    {
                        "task_id": task.id,
                        "code": f.code,
                        "message": f.message,
                        "attempt": attempt,
                        "will_retry": not final,
                        "failure_class": f.klass,
                    },
                    task.assigned_agent_id,
                    task.id,
                )
            ],
        )

    async def _mark_failed(self, task_id: str) -> None:
        async def upd(s: AsyncSession) -> None:
            t = await s.get(Task, task_id)
            if t is not None and t.status != "completed":
                t.status, t.finished_at = "failed", time.time()

        await mtx(self.d, self.c, extra=upd)

    # ------------------------------------------------------------------ one attempt
    async def _attempt(self, task: Task, worker: Member, attempt: int, limits: dict[str, Any]) -> int:
        await self._need(worker, "task.execute", task)
        repo = self.c.repo
        branch = f"task/{self.c.mission_id[-8:]}-{task.key}-g{task.generation}-a{attempt}"
        approved = await self._pr_approved(task.id)
        if approved is not None:  # reviewed and approved before an interruption: only the merge is left to do
            await self._merge(approved, task, worker, await repo.head(approved.branch))
            return approved.number
        waiting = await self._pr_waiting_for_review(task.id, branch)
        if waiting is not None:  # the work is done and was in review when the outcome got lost
            return await self._review_and_merge(waiting, task, worker, limits)
        files_now = await repo.files("main")
        directives = await self._directives()
        feedback = task.feedback or None
        if directives:
            feedback = f"{feedback or ''}\nOwner directives: {directives}".strip()
        lead = self.c.directives.get(task.id)
        if lead:
            feedback = f"{feedback or ''}\nYour team leader's directive: {lead}".strip()
        objective = await self._objective()
        args = (objective, task.key, task.title, task.description, attempt, files_now, feedback)
        spec = await self._spec_of_task(task.id)
        named: dict[str, Any] = {
            "owns": [str(p) for p in spec.get("owns") or []],
            "acceptance": [str(a) for a in spec.get("acceptance") or []],
            "edits_tests": bool(spec.get("edits_tests")),
            "contracts": [str(c) for c in spec.get("contracts") or []],
        }
        reads = [str(p) for p in spec.get("reads") or []]
        steps = int(limits.get("worker_steps") or 0)  # 0: one answer; more: a working session of that many steps
        if steps and await self._from_page(worker):
            steps = 0  # a chat page answers in the strict file format only: a session's ACTION steps skip its checks
        # The prompt must fit the worker's connection: a provider cuts a too-long prompt at its START, where the
        # instructions are. What is left after the fixed text and the system message is the room for file contents.
        room = await self._prompt_room(
            worker, len(P.worker_prompt(*args, can_run=self.d.verifier is not None, session=steps > 0, **named))
        )
        if room is not None and steps > 0:
            room //= 2  # the other half is for the steps taken so far
        context = await briefing.worker_context(
            repo,
            await self._dependency_outputs(task),
            "\n".join([task.title, task.description, feedback or "", *named["owns"], *reads]),
            total_limit=briefing.TOTAL_CHARS if room is None else min(briefing.TOTAL_CHARS, room),
        )
        notes = await recall.relevant(
            self.d,
            self.c,
            worker,
            task.id,
            f"{task.title}\n{task.description}",
            int(limits["recall_chars"]) if room is None else min(int(limits["recall_chars"]), room // 4),
        )
        if notes:
            context = f"{context}\n\n{notes}" if context else notes
        data: dict[str, Any] = {}
        if steps > 0:
            files, summary, data = await self._session(task, worker, attempt, args, context, steps, limits)
            deleted = [str(p) for p in data.get("delete") or []]
        else:
            prompt = P.worker_prompt(*args, context, can_run=self.d.verifier is not None, **named)
            files, summary, data = await self._ask_worker(task, worker, attempt, prompt, named, files_now)
            deleted = [str(p) for p in data.get("delete") or []]
        fake = (await self._quality()).fake_secrets
        for path, content in files:
            before = await repo.read_text(path, "main") or ""
            if adds_secret(before, content, fake):
                # the fingerprint names the value without showing it: the owner can list it as test data
                shown = ", ".join(new_secrets(before, content, fake))
                raise AttemptFailed(
                    "SECRET_IN_CHANGE",
                    f"{path} would add a credential, or overwrite one with its hidden placeholder. Nothing was saved."
                    + (f" SHA-256: {shown}" if shown else ""),
                    feedback=f"Do not put keys or tokens in {path}; leave a file whose value is hidden unchanged.",
                )
        try:
            await repo.commit_branch(branch, files, f"{task.key}: {task.title}", deleted)
        except (PathConflict, UnsafePath) as exc:  # the worker's file layout, not a fault of the engine
            raise AttemptFailed(
                "PATH_CONFLICT",
                f"The worker's files could not be written: {exc}",
                feedback=f"{exc}. Use paths that do not turn an existing file into a folder, or a folder into a file.",
            ) from exc
        stat = await repo.stat(branch)
        if not stat.files:
            raise AttemptFailed(
                "EMPTY_CHANGE",
                "The worker's change did not modify any file.",
                feedback="Your files were identical to the repository. Make a real change.",
            )
        summary = verify.unforged(summary)
        checked = await self._check(task, worker, attempt, branch, data.get("run"))
        if checked:
            summary = f"{summary}\n\n{checked}"[:6000]
        await self._need(worker, "pr.open", task)
        pr = await self._open_pr(task, worker, branch, stat.additions, stat.deletions, stat.files, summary, attempt)
        self.d.checkpoints.drop(self.c.mission_id, task.id)  # the work is in a pull request now
        if self.c.reviewer:
            await post_message(
                self.d,
                self.c,
                kind="direct",
                sender=worker.agent_id,
                recipient=self.c.reviewer.agent_id,
                content=f"Please review PR #{pr.number}: {pr.title}",
            )
        return await self._review_and_merge(pr, task, worker, limits)

    async def _spec_of_task(self, task_id: str) -> dict[str, Any]:
        async with self.d.db.session() as s:
            m = await s.get(Mission, self.c.mission_id)
            assert m is not None
            return dict(((m.state or {}).get("specs") or {}).get(task_id) or {})

    async def _from_page(self, member: Member) -> bool:
        """Whether this member's answers are read from a chat page (the browser bridge)."""
        async with self.d.db.session() as s:
            row = await s.get(ProviderConnection, str(member.spec.get("connection_id") or ""))
            return row is not None and row.kind == "browser_session"

    async def _ask_worker(
        self, task: Task, worker: Member, attempt: int, prompt: str, named: dict[str, Any], existing: list[str]
    ) -> tuple[list[tuple[str, str]], str, dict[str, Any]]:
        """One question, and at most one more when the answer's format cannot be read; then the task fails."""
        purpose = f"{task.id}:{self._n(task, attempt)}"
        from_page = await self._from_page(worker)
        asked = prompt
        for again in (False, True):
            text = await call_role(
                self.d, self.c, worker, asked, task_id=task.id, purpose=f"{purpose}:format" if again else purpose
            )
            if not from_page and not looks_like_blocks(text):
                return self._one_shot(text, task)  # a model reached without a page may still answer in JSON
            try:
                reply = parse_file_reply(text, from_page=from_page)
                check_ownership(reply, named["owns"], named["edits_tests"], set(existing))
                files = validate_files(reply.files) if reply.files else []
                if from_page:
                    files = [
                        (p, restore_blank_lines(await self.c.repo.read_text(p, "main") or "", text))
                        for p, text in files
                    ]
            except ReplyError as exc:
                code, message = exc.code, exc.message
            except GitError as exc:
                code, message = "UNSAFE_PATH", str(exc)
            else:
                data = {"delete": reply.delete, "run": reply.run}
                return files, (reply.summary or task.title)[:500], data
            if again:
                break
            asked = prompt + P.correction(code, message)
        raise AttemptFailed(
            "BAD_WORKER_OUTPUT",
            f"The worker's answer could not be used twice in a row. {code}: {message}",
            retry=False,
        )

    def _one_shot(self, text: str, task: Task) -> tuple[list[tuple[str, str]], str, dict[str, Any]]:
        """The worker's single JSON answer: its files, its summary and the whole object (for the ``run`` list)."""
        try:
            try:
                data = extract_json(text)
                if not isinstance(data, dict):
                    raise ValueError("not an object")
            except ValueError:
                data = lenient_worker_json(text)  # broken JSON (e.g. unescaped quotes in code) is rescued by its keys
                if data is None:
                    raise
            files = validate_files([f for f in data.get("files", []) if isinstance(f, dict)])
        except (ValueError, GitError) as exc:
            raise AttemptFailed(
                "BAD_WORKER_OUTPUT",
                f"The worker's answer could not be used: {exc}. Start of the reply: {text[:200]!r}",
                feedback=(
                    "Reply with ONLY the JSON object described, with valid relative file paths. "
                    'Inside "content" escape every double quote as \\" and every line break as \\n '
                    "(or use single quotes in the code)."
                ),
            ) from exc
        return files, str(data.get("summary") or task.title)[:500], data

    async def _session(
        self,
        task: Task,
        worker: Member,
        attempt: int,
        args: tuple[str, str, str, str, int, list[str], str | None],
        context: str,
        steps: int,
        limits: dict[str, Any],
    ) -> tuple[list[tuple[str, str]], str, dict[str, Any]]:
        """The worker works in several steps (see ``session``). Each tool call is authorized now and recorded."""
        repo = self.c.repo
        base = P.worker_prompt(*args, context, session=True)
        call_id = f"{task.id}:{self._n(task, attempt)}"

        async def ask(prompt: str, n: int) -> str:
            # The step's identity includes its exact text: a repeat of the same request is recognised (and resent as it
            # was), while a step that now reads differently (the sandbox printed something else) is a new request, not
            # a "same identity, different content" conflict.
            digest = hashlib.sha256(prompt.encode()).hexdigest()[:12]
            return await call_role(self.d, self.c, worker, prompt, task_id=task.id, purpose=f"{call_id}:s{n}:{digest}")

        async def allow(permission: str) -> str | None:
            try:
                await require_permission(self.d, self.c, worker, permission, task_id=task.id)
            except PermissionDenied as exc:
                return exc.message
            return None

        async def record(
            n: int, tool: str, call: dict[str, Any], output: dict[str, Any] | None, error: str | None, ms: int
        ) -> None:
            cid = f"{call_id}:s{n}"
            done: tuple[str, dict[str, Any]] = (
                (
                    "tool.execution.completed",
                    {"call_id": cid, "tool": f"workforce.{tool}", "output": output, "duration_ms": ms},
                )
                if error is None
                else (
                    "tool.execution.failed",
                    {
                        "call_id": cid,
                        "tool": f"workforce.{tool}",
                        "code": error.split(":", 1)[0],
                        "message": error[:500],
                        "duration_ms": ms,
                    },
                )
            )
            events: list[tuple[str, dict[str, Any], str | None, str | None]] = [
                (
                    "tool.execution.started",
                    {"call_id": cid, "tool": f"workforce.{tool}", "input": call.get("input", {})},
                    worker.agent_id,
                    task.id,
                ),
                (done[0], done[1], worker.agent_id, task.id),
            ]
            await mtx(self.d, self.c, events=events)

        async def room(fixed: int) -> int | None:
            return await self._prompt_room(worker, fixed)

        def one_shot(reply: str) -> dict[str, Any] | None:
            try:
                data = extract_json(reply)
            except ValueError:
                data = lenient_worker_json(reply)
            return data if isinstance(data, dict) and isinstance(data.get("files"), list) else None

        async def list_main() -> list[tuple[str, int]]:
            return await repo.tree("main")

        async def read_main(path: str) -> str | None:
            return await repo.read_text(path, "main")

        ref = RunRef(self.c.organization_id, self.c.run_id, worker.agent_id, "workforce")

        async def run_checks(
            written: dict[str, str], deleted: set[str], commands: list[verify.Command]
        ) -> list[verify.CommandResult]:
            assert self.d.verifier is not None
            files, missing = await verify.snapshot(repo, "main", written, deleted)
            async with self._alive(task.id):  # checks of one mission take turns
                return verify.not_checked(commands, files, missing) or await self.d.verifier.run(
                    ref, verify.workdir_for(task.key, attempt), files, commands
                )

        def alive() -> None:
            if self.c.pausing:  # between two steps: nothing is lost, the session continues after "resume"
                self.c.stop_reason[task.id] = "paused"
                raise asyncio.CancelledError
            self.c.activity[task.id] = time.monotonic()

        shared, offered = await self._shared_tools(worker)
        identity = {
            "attempt": attempt,
            "generation": task.generation,
            "restarts": task.restarts,
            "agent": worker.agent_id,
        }
        store = self.d.checkpoints

        waited = [0.0]  # this session's time spent waiting for the owner

        async def call_tool(n: int, tool: str, args: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
            assert self.d.tools is not None
            state["op_scope"] = f"{task.generation}.{task.restarts}"
            ctx = RunCtx(
                run_id=self.c.run_id,
                organization_id=self.c.organization_id,
                agent_id=worker.agent_id,
                agent_name=worker.name,
                spec=await current_spec(self.d, worker),  # a tool or permission taken away counts from now on
                conversation_id=None,  # no conversation and no user: their memory is not a worker's to read
                user_id=None,
                state=state,
                owns_run=False,
                task_id=task.id,
                event_prefix="workforce.",
            )

            try:
                async with self._alive(task.id):  # waiting for the owner or for the tool is not a stalled worker
                    return await run_tool_call(self.d.tools, ctx, tool, args, f"{call_id}:s{n}")
            except asyncio.CancelledError:
                asked = state.get("pending") or {}
                if asked.get("kind") == "approval":  # nobody can answer it any more: the resumed step asks again
                    await asyncio.shield(self._expire_approval(str(asked["approval_id"])))
                raise
            finally:
                self.c.excluded_s += ctx.excluded_s  # time spent waiting for the owner
                waited[0] += ctx.excluded_s
                state.pop("pending", None)

        def save(state: dict[str, Any]) -> None:
            store.save(self.c.mission_id, task.id, identity, state)

        hooks = session.Hooks(
            ask,
            allow,
            record,
            room,
            one_shot,
            alive,
            list_main,
            read_main,
            run_checks if self.d.verifier is not None else None,
            shared,
            offered,
            call_tool if self.d.tools is not None else None,
            save,
            lambda: waited[0],
        )
        work = session.Session(
            base,
            hooks,
            steps,
            timeout_s=float(limits["session_timeout_s"]),
            max_tokens=int(limits["session_tokens"]),
        )
        saved = store.load(self.c.mission_id, task.id, identity)
        if saved is not None:
            work.restore(saved["state"])
        try:
            result = await work.run()
        except session.SessionFailed as exc:
            raise AttemptFailed(exc.code, exc.message, feedback=exc.feedback) from exc
        if result.legacy is not None:  # the worker answered in the one-shot shape: honour it
            return self._one_shot(json.dumps(result.legacy), task)
        if result.stopped_by_limit:
            why = {
                "STEP_LIMIT": f"used all {steps} steps",
                "RUN_TIMEOUT": f"used up its {limits['session_timeout_s']} seconds",
                "TOKEN_LIMIT": f"used up its budget of about {limits['session_tokens']} tokens",
            }[result.stop_reason]
            raise AttemptFailed(
                "SESSION_INCOMPLETE",
                f"The worker {why} without saying it had finished; unfinished work is not accepted.",
                feedback=f"The last attempt {why}. Do less per step, finish sooner and end with FINAL.",
            )
        if not result.files and not result.deleted:
            raise AttemptFailed(
                "EMPTY_CHANGE",
                "The worker finished its session without writing any file.",
                feedback="You wrote no file. Use the write tool for every file of your change, then FINAL.",
            )
        return (
            validate_files([{"path": p, "content": c} for p, c in result.files]) if result.files else [],
            f"{result.summary or task.title} [{result.steps} steps]"[:500],
            {
                "run": result.commands,
                "delete": result.deleted,
            },  # what it checked while working decides again, on what it ships
        )

    @contextlib.asynccontextmanager
    async def _alive(self, task_id: str) -> AsyncIterator[None]:
        """Keep the task's sign of life fresh while it waits for something that has its own time limit."""

        async def beat() -> None:
            while True:
                self.c.activity[task_id] = time.monotonic()
                await asyncio.sleep(1)

        ticker = asyncio.create_task(beat())
        try:
            yield
        finally:
            ticker.cancel()

    async def _expire_approval(self, approval_id: str) -> None:
        async with self.d.db.session() as s:
            row = await s.get(Approval, approval_id)
            if row is not None and row.status == "pending":
                row.status = "expired"
                await s.commit()

    async def _shared_tools(self, worker: Member) -> tuple[frozenset[str], str]:
        """The platform tools a worker may be routed to, and the prompt lines for those this agent holds. Sandbox
        tools of the chat runtime are left out: they act on a workspace the whole mission would share."""
        deps = self.d.tools
        if deps is None:
            return frozenset(), ""
        extra = await deps.extra_tools(self.c.organization_id) if deps.extra_tools else {}
        known = {t.name: t for t in deps.gateway.all(extra)}
        names = frozenset(n for n in known if n in PLATFORM_TOOLS or n in extra)
        lines = []
        for name in sorted(names & set(worker.spec.get("tools") or [])):
            tool = known[name]
            keys = ", ".join(f'"{k}": ...' for k in (tool.input_schema.get("required") or []))
            about = " ".join(tool.description.split())[:160]  # an MCP server wrote this text: one short line of it
            lines.append(f'ACTION: {{"tool": "{name}", "input": {{{keys}}}}}  ({about})')
        return names, "\n".join(lines)

    async def _check(self, task: Task, worker: Member, attempt: int, branch: str, wanted: Any) -> str:
        """The gate: the checks the worker asked for, run in the sandbox on the files of its own branch. Only a pass
        lets the change on to review and merge; failed, refused, incomplete and not run all stop it here, so no reply
        of a reviewer can wave it through. The required checks of the project and of the mission come first and cannot
        be left out."""
        required = await self._required_checks()
        if required:
            asked = [str(c).strip() for c in wanted] if isinstance(wanted, list) else []
            # Nothing is cut silently: the worker's own come after the required ones, and more of them than may be
            # asked for is refused like any other command that may not run, which stops the change.
            wanted = list(dict.fromkeys([*required, *asked]))
        limit = len(required) + verify.MAX_COMMANDS
        report = await self._run_checks(task, worker, verify.workdir_for(task.key, attempt), branch, wanted, limit)
        passed = [str(c).strip() for c in wanted] if isinstance(wanted, list) else []
        await self._remember_checks(await self.c.repo.head(branch), passed)
        return report

    async def integration_check(self) -> str | None:
        """The required checks, run once on main after every part is merged. None: they passed, or none is required
        or no sandbox exists. Otherwise the report of what failed."""
        required = await self._required_checks()
        if not required or self.d.verifier is None:
            return None
        commands, refused = verify.parse_commands(required, len(required))
        if not commands:
            return None
        files, missing = await verify.snapshot(self.c.repo, "main")
        ref = RunRef(
            self.c.organization_id, self.c.run_id, self.c.manager.agent_id if self.c.manager else None, "workforce"
        )
        results = verify.not_checked(commands, files, missing) or await self.d.verifier.run(
            ref, "verify/integration", files, commands
        )
        if verify.verdict(results, refused) == "pass":
            return None
        return verify.render(results, refused)

    async def _remember_checks(self, head: str, passed: list[str]) -> None:
        """Kept in memory (what passed in this process) and with the mission (what to run again after a restart)."""
        self.c.checked[head] = passed
        if not passed:
            return

        async def upd(s: AsyncSession) -> None:
            m = await s.get(Mission, self.c.mission_id)
            assert m is not None
            state = dict(m.state or {})
            m.state = {**state, "checked": {**state.get("checked", {}), head: passed}}

        await mtx(self.d, self.c, extra=upd)

    async def _checks_recorded(self, head: str) -> list[str]:
        async with self.d.db.session() as s:
            m = await s.get(Mission, self.c.mission_id)
            assert m is not None
            return list(((m.state or {}).get("checked") or {}).get(head, []))

    async def _run_checks(
        self, task: Task, worker: Member, workdir: str, ref_name: str, wanted: Any, limit: int
    ) -> str:
        if not wanted:
            return ""
        commands, refused = verify.parse_commands(wanted, limit)
        if not commands:
            raise AttemptFailed(
                "CHECK_REFUSED", "None of the requested checks may run.", feedback=verify.render([], refused)
            )
        await self._need(worker, "sandbox.exec", task)
        if self.d.verifier is None:
            raise AttemptFailed("CHECKS_NOT_RUN", "The checks did not run: no sandbox is configured.", retry=False)
        repo = self.c.repo
        files, missing = await verify.snapshot(repo, ref_name)
        ref = RunRef(self.c.organization_id, self.c.run_id, worker.agent_id, "workforce")
        async with self._alive(task.id):
            results = verify.not_checked(commands, files, missing) or await self.d.verifier.run(
                ref, workdir, files, commands
            )
        report = verify.render(results, refused)
        status = verify.verdict(results, refused)
        if status == "pass":
            return report
        if status == "fail":
            raise AttemptFailed("CHECKS_FAILED", "A check the worker ran in the sandbox failed.", feedback=report)
        if all(r.ran for r in results):  # what ran passed, but a requested command was refused
            raise AttemptFailed("CHECK_REFUSED", "A requested check may not run.", feedback=report)
        # the sandbox or the project is the obstacle: another attempt by the worker cannot remove it
        why = next((r.reason for r in results if not r.ran), "")
        code, said = (
            ("CHECKS_INCOMPLETE", "were incomplete") if status == "incomplete" else ("CHECKS_NOT_RUN", "did not run")
        )
        raise AttemptFailed(code, f"The checks {said}, so the change is not accepted: {why}", retry=False)

    async def _prompt_room(self, member: Member, fixed_chars: int) -> int | None:
        """How many characters of context fit beside ``fixed_chars`` of prompt in the member's connection (None: the
        connection has no window to respect)."""
        cid = member.spec.get("connection_id")
        if not cid:
            return None
        async with self.d.db.session() as s:
            row = await s.get(ProviderConnection, str(cid))
        allowed = limits.prompt_chars(row.kind, row.config) if row is not None else None
        if allowed is None:
            return None
        return max(0, allowed - fixed_chars - briefing.SYSTEM_RESERVE_CHARS)

    async def _dependency_outputs(self, task: Task) -> list[briefing.DependencyOutput]:
        """What the completed tasks this one depends on delivered: their merged change's summary and files, in plan
        order. Only merged work counts (it is what the main branch holds)."""
        async with self.d.db.session() as s:
            rows = (
                await s.execute(
                    select(Task, PullRequest)
                    .join(TaskDependency, TaskDependency.depends_on_task_id == Task.id)
                    .join(PullRequest, PullRequest.id == Task.pr_id)
                    .where(
                        TaskDependency.task_id == task.id,
                        Task.mission_id == self.c.mission_id,
                        Task.status == "completed",
                        PullRequest.status == "merged",
                    )
                    .order_by(Task.position, Task.key)
                )
            ).all()
        return [
            briefing.DependencyOutput(key=t.key, title=t.title, summary=pr.body or "", files=list(pr.files or []))
            for t, pr in rows
        ]

    async def _pr_approved(self, task_id: str) -> PullRequest | None:
        """A pull request of this task the reviewer approved and nobody merged or closed: NEXUS stopped while the merge
        waited (for the owner, for the merge lock, for the checks). Its work and its review are not bought again."""
        async with self.d.db.session() as s:
            pr = (
                (
                    await s.execute(
                        select(PullRequest)
                        .where(PullRequest.task_id == task_id, PullRequest.status == "approved")
                        .order_by(PullRequest.number.desc())
                    )
                )
                .scalars()
                .first()
            )
        if pr is None:
            return None
        try:
            await self.c.repo.head(pr.branch)
        except GitError:  # the branch is gone: there is nothing left to merge
            return None
        return pr

    async def _pr_waiting_for_review(self, task_id: str, branch: str) -> PullRequest | None:
        async with self.d.db.session() as s:
            pr = (
                await s.execute(
                    select(PullRequest).where(
                        PullRequest.task_id == task_id, PullRequest.branch == branch, PullRequest.status == "open"
                    )
                )
            ).scalar_one_or_none()
            if pr is None or not await recovery.pending_review(s, self.c.mission_id, pr.id):
                return None
            return pr

    async def _review_and_merge(self, pr: PullRequest, task: Task, worker: Member, limits: dict[str, Any]) -> int:
        reviewed = await self.c.repo.head(pr.branch)  # what the reviewer is shown, and all that may be merged
        verdict = await self._review(pr, task, limits)
        if verdict.verdict == "request_changes":
            await self._close_pr(pr, "changes_requested")
            rounds = int(limits.get("max_review_rounds", 2))
            sent_back = await self._times_sent_back(task.id)
            raise AttemptFailed(
                "CHANGES_REQUESTED",
                "The reviewer asked for changes."
                if sent_back <= rounds
                else f"The reviewer asked for changes {sent_back} times; the limit is {rounds} rounds of correction.",
                retry=sent_back <= rounds,
                feedback="; ".join(verdict.comments) or verdict.summary or "Please address the review.",
            )
        await self._merge(pr, task, worker, reviewed)
        return pr.number

    async def _times_sent_back(self, task_id: str) -> int:
        async with self.d.db.session() as s:
            return int(
                (
                    await s.execute(
                        select(func.count())
                        .select_from(Review)
                        .join(PullRequest, PullRequest.id == Review.pr_id)
                        .where(PullRequest.task_id == task_id, Review.verdict == "request_changes")
                    )
                ).scalar_one()
            )

    async def _quality(self) -> Quality:
        async with self.d.db.session() as s:
            return await get_quality(s, self.c.organization_id)

    async def _required_checks(self) -> list[str]:
        """The project's (as they are now), then the mission's own: a mission adds, it never takes away."""
        async with self.d.db.session() as s:
            m = await s.get(Mission, self.c.mission_id)
            assert m is not None
            own = [str(c) for c in (m.state or {}).get("required_checks") or []]
            return list(dict.fromkeys([*(await get_quality(s, self.c.organization_id)).required_checks, *own]))

    async def _check_before_merge(self, pr: PullRequest, task: Task, worker: Member, reviewed: str) -> None:
        """What the review-time gate could not see: main moved since (when the owner asks for the merge result to be
        checked), a check became required meanwhile, or NEXUS restarted and no longer knows what had passed."""
        required = await self._required_checks()
        done = self.c.checked.get(reviewed)  # None: NEXUS restarted since, so what passed then is run again
        before = done if done is not None else await self._checks_recorded(reviewed)
        everything = list(dict.fromkeys([*required, *before]))
        ref: str | None = None
        if (await self._quality()).check_merge_result and await self.c.repo.behind(pr.branch):
            wanted = everything
            ref = await self.c.repo.merged_tree(pr.branch)  # None: it conflicts, and the merge itself will say so
        else:
            wanted = everything if done is None or not set(required) <= set(done) else []
            ref = pr.branch
        if not wanted or ref is None:
            return
        try:
            await self._run_checks(task, worker, verify.workdir_for(task.key, 0), ref, wanted, len(wanted))
        except AttemptFailed:
            await self._close_pr(pr, "checks_failed")
            raise

    async def _objective(self) -> str:
        async with self.d.db.session() as s:
            m = await s.get(Mission, self.c.mission_id)
            assert m is not None
            return m.objective

    async def _open_pr(
        self,
        task: Task,
        worker: Member,
        branch: str,
        adds: int,
        dels: int,
        files: list[str],
        summary: str,
        attempt: int,
    ) -> PullRequest:
        pr_holder: list[PullRequest] = []

        async def create(s: AsyncSession) -> None:
            number = (
                int(
                    (
                        await s.execute(
                            select(func.coalesce(func.max(PullRequest.number), 0)).where(
                                PullRequest.mission_id == self.c.mission_id
                            )
                        )
                    ).scalar_one()
                )
                + 1
            )
            pr = PullRequest(
                id=new_id("pr"),
                organization_id=self.c.organization_id,
                mission_id=self.c.mission_id,
                task_id=task.id,
                number=number,
                branch=branch,
                title=f"{task.title}",
                body=summary,
                status="open",
                additions=adds,
                deletions=dels,
                files=files,
                author_agent_id=worker.agent_id,
            )
            s.add(pr)
            t = await s.get(Task, task.id)
            assert t is not None
            t.branch, t.pr_id = branch, pr.id
            pr_holder.append(pr)
            await s.flush()

        await mtx(self.d, self.c, extra=create)
        pr = pr_holder[0]
        await mtx(
            self.d,
            self.c,
            events=[
                (
                    "pr.opened",
                    {
                        "pr_id": pr.id,
                        "number": pr.number,
                        "task_id": task.id,
                        "branch": branch,
                        "title": pr.title,
                        "additions": adds,
                        "deletions": dels,
                    },
                    worker.agent_id,
                    task.id,
                )
            ],
        )
        return pr

    async def _close_pr(self, pr: PullRequest, reason: str) -> None:
        async def upd(s: AsyncSession) -> None:
            row = await s.get(PullRequest, pr.id)
            if row is not None and row.status != "merged":
                row.status = "changes_requested" if reason == "changes_requested" else "closed"

        await mtx(
            self.d,
            self.c,
            extra=upd,
            events=[
                ("pr.closed", {"pr_id": pr.id, "number": pr.number, "reason": reason}, pr.author_agent_id, pr.task_id)
            ],
        )

    # ------------------------------------------------------------------ review
    async def _review(self, pr: PullRequest, task: Task, limits: dict[str, Any]) -> Verdict:
        reviewer = self.c.reviewer
        if reviewer is None:
            raise AttemptFailed("NO_REVIEWER", "The team has no reviewer.", retry=False)
        if reviewer.agent_id == pr.author_agent_id:
            raise AttemptFailed("NO_INDEPENDENT_REVIEWER", "Nobody may review their own change.", retry=False)
        await self._need(reviewer, "pr.review", task)
        diff = await self.c.repo.diff(pr.branch)
        objective = await self._objective()
        fixed = len(P.reviewer_prompt(pr.number, pr.title, pr.body, "", True, task.description, objective))
        room = await self._prompt_room(reviewer, fixed)
        diff_room = briefing.REVIEW_TOTAL_CHARS if room is None else room // 2  # the diff may take half of what is left
        if len(diff) > diff_room:
            diff = diff[: max(0, diff_room)] + "\n… (diff shortened)\n"
        on_main = [p for p, _size in await self.c.repo.tree("main")]
        spec = await self._spec_of_task(task.id)
        background = [
            *briefing.mentioned(on_main, f"{task.title}\n{task.description}"),
            *[str(p) for p in spec.get("reads") or [] if p in on_main],
            *[p for p in on_main if p.lower() in briefing.MANIFESTS],
        ]
        files = await briefing.review_context(
            self.c.repo,
            pr.branch,
            list(pr.files or []),
            background=background,
            total_limit=briefing.REVIEW_TOTAL_CHARS
            if room is None
            else min(briefing.REVIEW_TOTAL_CHARS, room - len(diff)),
        )
        verdict: Verdict | None = None
        for strict in (False, True):  # a reply that is not valid JSON is retried once with a strict-JSON prompt
            text = await call_role(
                self.d,
                self.c,
                reviewer,
                P.reviewer_prompt(pr.number, pr.title, pr.body, diff, strict, task.description, objective, files),
                task_id=task.id,
                purpose=f"review:{pr.id}:{'strict' if strict else 'first'}",
            )
            try:
                verdict = parse_verdict(text)
                break
            except ValueError:
                continue
        escalated = verdict is None
        if verdict is None:
            verdict = await self._escalate(pr, task, reviewer)
        await self._record_review(pr, reviewer, verdict, escalated, task)
        return verdict

    async def _escalate(self, pr: PullRequest, task: Task, reviewer: Member) -> Verdict:
        """The reviewer's verdict could not be parsed twice: the owner decides (never a silent default)."""
        approval_id = new_id("apr")

        async def create(s: AsyncSession) -> None:
            s.add(
                Approval(
                    id=approval_id,
                    organization_id=self.c.organization_id,
                    run_id=self.c.run_id,
                    agent_id=reviewer.agent_id,
                    tool_name="review_verdict",
                    tool_input={
                        "pr": pr.number,
                        "title": pr.title,
                        "files": pr.files,
                        "question": "The reviewer's answer could not be understood. Approve this change?",
                    },
                )
            )
            await s.flush()
            await audit(
                s,
                self.c.organization_id,
                "approval.requested",
                agent_id=reviewer.agent_id,
                target_type="approval",
                target_id=approval_id,
                details={"tool": "review_verdict"},
            )

        await mtx(
            self.d,
            self.c,
            extra=create,
            run_status="waiting_approval",
            events=[
                (
                    "approval.requested",
                    {
                        "approval_id": approval_id,
                        "call_id": f"review-{pr.number}",
                        "tool": "review_verdict",
                        "input": {"pr": pr.number, "title": pr.title},
                    },
                    reviewer.agent_id,
                    task.id,
                )
            ],
        )
        decided = await self._wait_human(approval_id)
        await mtx(self.d, self.c, run_status="running")
        if decided.status == "approved":
            return Verdict("approve", "Approved by the owner after an unreadable reviewer answer.", [])
        return Verdict("request_changes", "Rejected by the owner.", [decided.reason or "The owner asked for changes."])

    async def _record_review(self, pr: PullRequest, reviewer: Member, v: Verdict, escalated: bool, task: Task) -> None:
        async def save(s: AsyncSession) -> None:
            rounds = int(
                (await s.execute(select(func.count()).select_from(Review).where(Review.pr_id == pr.id))).scalar_one()
            )
            s.add(
                Review(
                    id=new_id("rev"),
                    organization_id=self.c.organization_id,
                    pr_id=pr.id,
                    reviewer_agent_id=reviewer.agent_id,
                    verdict="escalated" if escalated else v.verdict,
                    summary=v.summary,
                    comments=v.comments,
                    round=rounds + 1,
                )
            )
            row = await s.get(PullRequest, pr.id)
            assert row is not None
            row.verdict = v.verdict
            row.status = "approved" if v.verdict == "approve" else "changes_requested"

        await mtx(
            self.d,
            self.c,
            extra=save,
            events=[
                (
                    "pr.reviewed",
                    {"pr_id": pr.id, "number": pr.number, "verdict": v.verdict, "reviewer_agent_id": reviewer.agent_id},
                    reviewer.agent_id,
                    task.id,
                )
            ],
        )
        author = pr.author_agent_id
        if author:
            await post_message(
                self.d,
                self.c,
                kind="direct",
                sender=reviewer.agent_id,
                recipient=author,
                content=f"PR #{pr.number}: {v.verdict}. {v.summary}",
            )

    # ------------------------------------------------------------------ merge (protected branch: always needs approval)
    async def _approve_by_policy(
        self, approval_id: str, worker: Member, task: Task, tool: str, category: str
    ) -> Approval:
        """Record an approval the policy gave, the way an owner's would be recorded (history and audit stay whole)."""
        reason = f"Approved by policy ({category}: auto)."

        async def decide(s: AsyncSession) -> None:
            row = await s.get(Approval, approval_id)
            assert row is not None
            row.status, row.decided_at, row.reason = "approved", time.time(), reason
            await audit(
                s,
                self.c.organization_id,
                "approval.approved",
                agent_id=worker.agent_id,
                target_type="approval",
                target_id=approval_id,
                details={"tool": tool, "policy": category},
            )

        await mtx(
            self.d,
            self.c,
            extra=decide,
            events=[
                (
                    "approval.approved",
                    {"approval_id": approval_id, "tool": tool, "reason": reason},
                    worker.agent_id,
                    task.id,
                )
            ],
        )
        async with self.d.db.session() as s:
            row = await s.get(Approval, approval_id)
            assert row is not None
            return row

    async def _merge(self, pr: PullRequest, task: Task, worker: Member, reviewed: str) -> None:
        if self.c.manager is not None:  # the merge is the general manager's act (the approval policy still decides)
            try:
                await self._need(self.c.manager, "pr.merge", task)
            except AttemptFailed:
                await self._close_pr(pr, "permission_denied")
                raise
        # Do not ask the owner to approve a merge that cannot work: main may have moved since the branch was made.
        clash = await self.c.repo.conflicts(pr.branch)
        if clash:
            await self._close_pr(pr, "conflict")
            raise AttemptFailed(
                "MERGE_CONFLICT",
                f"The change conflicts with main in: {', '.join(clash)}.",
                feedback=f"main changed and conflicts in {', '.join(clash)}. Redo your change on it.",
            )
        async with self.d.db.session() as s:
            policy = await policies.policy_of(s, self.c.organization_id, "merge_main")
        if policy == policies.DISABLED:
            await self._close_pr(pr, "merge_disabled")
            raise AttemptFailed(
                "MERGE_DISABLED", "Merging into main is turned off by the approval policy (merge_main).", retry=False
            )
        approval_id = new_id("apr")
        detail = {
            "pr": pr.number,
            "title": pr.title,
            "branch": pr.branch,
            "base": "main",
            "files": pr.files,
            "additions": pr.additions,
            "deletions": pr.deletions,
        }

        async def create(s: AsyncSession) -> None:
            s.add(
                Approval(
                    id=approval_id,
                    organization_id=self.c.organization_id,
                    run_id=self.c.run_id,
                    agent_id=worker.agent_id,
                    tool_name="merge_pr",
                    tool_input=detail,
                )
            )
            await s.flush()
            await audit(
                s,
                self.c.organization_id,
                "approval.requested",
                agent_id=worker.agent_id,
                target_type="approval",
                target_id=approval_id,
                details={"tool": "merge_pr", "pr": pr.number},
            )

        await mtx(
            self.d,
            self.c,
            extra=create,
            events=[
                (
                    "approval.requested",
                    {"approval_id": approval_id, "call_id": f"pr-{pr.number}", "tool": "merge_pr", "input": detail},
                    worker.agent_id,
                    task.id,
                )
            ],
        )
        if policy == policies.AUTO:
            decided = await self._approve_by_policy(approval_id, worker, task, "merge_pr", "merge_main")
        else:
            decided = await self._wait_human(approval_id)
        if decided.status != "approved":
            await self._close_pr(pr, "merge_rejected")
            raise AttemptFailed("MERGE_REJECTED", "The owner did not approve the merge.", retry=False)
        # One merge at a time into the protected branch. The checks run under this lock can take minutes, so a task
        # waiting for its turn shows signs of life: a queue is not a stalled worker.
        async with self._alive(task.id), self.c.merge_lock:
            if await self.c.repo.head(pr.branch) != reviewed:
                await self._close_pr(pr, "changed_after_review")
                raise AttemptFailed("CHANGED_AFTER_REVIEW", "The branch changed after it was reviewed.")
            await self._check_before_merge(pr, task, worker, reviewed)
            try:
                commit = await self.c.repo.merge(pr.branch, f"Merge PR #{pr.number}: {pr.title}")
            except MergeConflict as conflict:
                await self._close_pr(pr, "conflict")
                raise AttemptFailed(
                    "MERGE_CONFLICT",
                    f"The change conflicts with main in: {', '.join(conflict.files)}.",
                    feedback=f"main changed and conflicts in {', '.join(conflict.files)}. Redo your change on it.",
                ) from conflict
            except GitError as exc:
                raise AttemptFailed("MERGE_FAILED", f"The merge failed: {exc}") from exc

        async def merged(s: AsyncSession) -> None:
            row = await s.get(PullRequest, pr.id)
            assert row is not None
            row.status, row.merge_commit, row.merged_at = "merged", commit, time.time()

        await mtx(
            self.d,
            self.c,
            extra=merged,
            events=[
                ("pr.merged", {"pr_id": pr.id, "number": pr.number, "merge_commit": commit}, worker.agent_id, task.id)
            ],
        )
        await self.c.repo.delete_branch(pr.branch)
