"""Work goes on around an unknown outcome, and the outcome is settled without guessing.

When a mission's model call ends in doubt, only the task that made it is set aside (``unresolved``); everything that
does not depend on it continues. A record in ``operation_recoveries`` then drives reconciliation. It lives in the
database, so a restart loses nothing, and each check takes a lease, so two checkers never act on the same operation.

One check does the first of these that applies:

* the ledger already says what happened (the owner decided, or a check was interrupted after recording it);
* the provider can be asked by key without sending anything: its answer is recorded;
* asking the model again cannot do harm (a stateless provider): the same request goes to the SAME connection again;
* the provider recognises a repeated key and still has the key store the request went to: the same key is sent again;
* nothing can tell: the operation stays unknown and the owner is asked.

Checks are spaced by exponential back-off and limited in number. An unknown outcome is never recorded as success or
failure by running out of checks.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import and_, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.connections.base import ConnectionFailure, OperationStatus
from app.core import retry_policy
from app.core.ids import new_id
from app.db.models import (
    Agent,
    ExternalOperation,
    Mission,
    OperationRecovery,
    ProviderConnection,
    PullRequest,
    Run,
    Task,
)
from app.events.store import append_event
from app.services import external_ops as ext
from app.services.audit import audit

from .context import TERMINAL, WorkforceDeps, emergency_engaged, load_member_spec

if TYPE_CHECKING:
    from .engine import WorkforceEngine

log = logging.getLogger("nexus.workforce.recovery")

WAITING, CHECKING, RELEASED, NEEDS, CLOSED = "waiting", "checking", "released", "needs_intervention", "closed"
# the mission states in which tasks are being executed
RUNNING = ("running", "running_with_blocked_tasks")
# the mission states in which nothing can run until an outcome is settled
STALLED = ("recovering", "needs_intervention")
SOURCE = "software_team"
# The bridge forgets FINISHED requests after 14 days: "no record of this key" means "never received" only well before.
ABSENT_TRUSTED_S = 7 * 24 * 3600
LEASE_S = 120.0
MAX_HISTORY = 50


def delay_s(limits: dict[str, Any], checks: int) -> float:
    """Seconds before check number ``checks + 1``: base, 2x base, 4x base ... up to the cap."""
    base = float(limits.get("recovery_backoff_s", 15))
    cap = float(limits.get("recovery_backoff_max_s", 600))
    return float(min(cap, base * (2 ** min(checks, 30))))


def _note(rec: OperationRecovery, decision: str, note: str, now: float) -> None:
    entry = {"at": now, "check": rec.checks, "state": rec.state, "decision": decision, "note": note[:300]}
    items = [*(rec.history or []), entry]
    rec.history = items if len(items) <= MAX_HISTORY else [items[0], *items[-(MAX_HISTORY - 1) :]]
    rec.decision, rec.updated_at = decision, now


def view(rec: OperationRecovery) -> dict[str, Any]:
    return {
        "id": rec.id,
        "operation_id": rec.operation_id,
        "task_id": rec.task_id,
        "connection_id": rec.connection_id,
        "state": rec.state,
        "decision": rec.decision,
        "checks": rec.checks,
        "max_checks": rec.max_checks,
        "next_check_at": rec.next_check_at if rec.state == WAITING else None,
        "last_checked_at": rec.last_checked_at,
        "last_error": rec.last_error,
        "history": rec.history,
    }


async def _operation(s: AsyncSession, organization_id: str, op_key: str) -> ExternalOperation | None:
    return (
        await s.execute(
            select(ExternalOperation).where(
                ExternalOperation.organization_id == organization_id, ExternalOperation.op_key == op_key
            )
        )
    ).scalar_one_or_none()


async def _record_of(s: AsyncSession, operation_id: str) -> OperationRecovery | None:
    return (
        await s.execute(select(OperationRecovery).where(OperationRecovery.operation_id == operation_id))
    ).scalar_one_or_none()


async def _upsert(
    s: AsyncSession, m: Mission, op: ExternalOperation, task_id: str | None, connection_id: str | None, now: float
) -> OperationRecovery:
    """The one record of this operation: a second doubt about it continues the same count of checks."""
    rec = await _record_of(s, op.id)
    if rec is None:
        rec = OperationRecovery(
            id=new_id("rec"),
            organization_id=m.organization_id,
            operation_id=op.id,
            op_key=op.op_key,
            mission_id=m.id,
            task_id=task_id,
            connection_id=connection_id or op.target,
            state=WAITING,
            checks=0,
            max_checks=int(m.limits.get("recovery_max_checks", 8)),
            history=[],
        )
        s.add(rec)
    rec.connection_id = connection_id or rec.connection_id
    rec.lease_owner = rec.lease_until = None
    return rec


async def sync_status(s: AsyncSession, m: Mission) -> None:
    """A mission that can do nothing else is ``recovering`` while NEXUS can still check, else it needs the owner."""
    if m.status not in STALLED:
        return
    await s.flush()
    states = set(
        (await s.execute(select(OperationRecovery.state).where(OperationRecovery.mission_id == m.id))).scalars()
    )
    if states & {WAITING, CHECKING}:
        m.status = "recovering"
    elif NEEDS in states:
        m.status = "needs_intervention"


async def quarantine(
    deps: WorkforceDeps,
    *,
    organization_id: str,
    mission_id: str,
    op_key: str,
    connection_id: str | None,
    task_id: str | None,
    code: str,
    message: str,
) -> bool:
    """Set the work that waits for this outcome aside and schedule its reconciliation, in one transaction.

    ``task_id`` None: the doubt is about the mission's own planning call, so the whole mission waits (there is no
    other work yet). False when the operation is not in the ledger: nothing could ever be reconciled."""
    now = time.time()
    async with deps.db.session() as s:
        m = await s.get(Mission, mission_id)
        op = await _operation(s, organization_id, op_key)
        if m is None or op is None:
            return False
        rec = await _upsert(s, m, op, task_id, connection_id, now)
        rec.last_error = {"code": code, "message": message[:500]}
        rec.state = NEEDS if rec.checks >= rec.max_checks else WAITING
        rec.next_check_at = now + delay_s(m.limits, rec.checks)
        _note(rec, "quarantined", message, now)
        agent_id = op.agent_id
        if task_id:
            t = await s.get(Task, task_id)
            if t is not None:
                t.status = "unresolved"
                t.error = {"code": "OUTCOME_UNKNOWN", "message": message, "uncertain": True, "operation_id": op.id}
        else:
            m.status = "recovering"
            await sync_status(s, m)
            run = await s.get(Run, m.run_id) if m.run_id else None
            if run is not None:
                run.status = "paused"
        await append_event(
            s,
            organization_id=organization_id,
            event_type="task.unresolved",
            run_id=m.run_id,
            agent_id=agent_id,
            task_id=task_id,
            source_runtime=SOURCE,
            payload={"mission_id": m.id, "operation_id": op.id, "code": code, "message": message[:500]},
        )
        await s.commit()
    return True


async def resume_in_place(s: AsyncSession, m: Mission, t: Task, *, count_attempt: bool) -> bool:
    """A task cut off in the middle of a call (restart, stall) must come back as the SAME attempt.

    A new attempt number would be a new identity: the ledger would not recognise it and the request would be sent
    again as if it were new. Calls to a stateless model are left alone: asking again does no harm. True when the task
    had such a call. ``count_attempt``: the attempt was counted and has to be given back."""
    prefixes = [f"model:{m.id}:{t.id}:"]
    if t.pr_id:
        prefixes.append(f"model:{m.id}:review:{t.pr_id}:")
    ops = list(
        (
            await s.execute(
                select(ExternalOperation).where(
                    ExternalOperation.organization_id == m.organization_id,
                    ExternalOperation.task_id == t.id,
                    ExternalOperation.status == "started",
                    ExternalOperation.idempotency != "stateless",
                    or_(*(ExternalOperation.op_key.startswith(p, autoescape=True) for p in prefixes)),
                )
            )
        ).scalars()
    )
    now = time.time()
    for op in ops:
        rec = await _upsert(s, m, op, t.id, None, now)
        rec.state, rec.next_check_at = RELEASED, now
        _note(rec, "interrupted", "the call was cut off; it is continued under the same identity", now)
    if ops and count_attempt:
        t.attempts = max(0, t.attempts - 1)
    return bool(ops)


async def pending_review(s: AsyncSession, mission_id: str, pr_id: str) -> bool:
    """A review of this pull request is being reconciled: the pull request must be kept and reviewed, not redone."""
    found = await s.execute(
        select(OperationRecovery.id)
        .where(
            OperationRecovery.mission_id == mission_id,
            OperationRecovery.state != CLOSED,
            OperationRecovery.op_key.startswith(f"model:{mission_id}:review:{pr_id}:", autoescape=True),
        )
        .limit(1)
    )
    return found.first() is not None


async def doubtful_connections(s: AsyncSession, mission_id: str) -> set[str]:
    """Connections with an outcome still open in this mission: other work prefers other workers."""
    rows = await s.execute(
        select(OperationRecovery.connection_id).where(
            OperationRecovery.mission_id == mission_id, OperationRecovery.state.in_((WAITING, CHECKING, NEEDS))
        )
    )
    return {str(c) for c in rows.scalars() if c}


async def close_all(s: AsyncSession, mission_id: str, reason: str) -> None:
    """The mission ended: stop checking. The ledger keeps saying "unknown" about whatever is unknown."""
    now = time.time()
    for rec in (
        await s.execute(
            select(OperationRecovery).where(
                OperationRecovery.mission_id == mission_id, OperationRecovery.state != CLOSED
            )
        )
    ).scalars():
        settled = rec.state == RELEASED  # its decision stays the record of how it was settled
        rec.state, rec.lease_owner, rec.lease_until = CLOSED, None, None
        if not settled:
            _note(rec, reason, "", now)


# ---------------------------------------------------------------------------------------------- the scheduler
@dataclass
class Decision:
    # reuse: run the same attempt again (the ledger replays the answer, or the same request is repeated safely)
    # retry: confirmed not done, so the ordinary retry policy applies
    # wait: still unknown, check again later          intervene: only the owner can tell
    action: str
    name: str
    note: str = ""


class RecoveryScheduler:
    def __init__(self, engine: WorkforceEngine, interval_s: float = 1.0) -> None:
        self.engine = engine
        self.d = engine.d
        self.interval_s = interval_s
        self._loop_task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._loop_task is None or self._loop_task.done():
            self._loop_task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        task, self._loop_task = self._loop_task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self.interval_s)
            try:
                await self.tick()
            except Exception:  # one bad pass must not end reconciliation for good
                log.exception("recovery pass failed")

    async def tick(self, now: float | None = None) -> int:
        """Check every operation that is due. At most one per connection in a pass, so a provider is never flooded."""
        now = time.time() if now is None else now
        settled = ExternalOperation.status.in_(("succeeded", "failed", "replay"))
        async with self.d.db.session() as s:
            due = (
                await s.execute(
                    select(OperationRecovery.id, OperationRecovery.connection_id)
                    .join(ExternalOperation, ExternalOperation.id == OperationRecovery.operation_id)
                    .where(
                        or_(
                            and_(OperationRecovery.state == WAITING, OperationRecovery.next_check_at <= now),
                            and_(OperationRecovery.state.in_((WAITING, NEEDS)), settled),
                            and_(OperationRecovery.state == CHECKING, OperationRecovery.lease_until <= now),
                        )
                    )
                    .order_by(OperationRecovery.next_check_at)
                    .limit(50)
                )
            ).all()
        asked: set[str | None] = set()
        n = 0
        for rec_id, connection_id in due:
            if connection_id in asked:
                continue
            token = await self._claim(rec_id, now)
            if token is None:
                continue
            asked.add(connection_id)
            n += 1
            await self._reconcile(rec_id, token, now)
        await self._wake()
        return n

    async def _claim(self, rec_id: str, now: float) -> str | None:
        """Take the lease on one record. None: somebody else has it (or it moved on)."""
        token = uuid.uuid4().hex
        async with self.d.db.session() as s:
            took = await s.execute(
                update(OperationRecovery)
                .where(
                    OperationRecovery.id == rec_id,
                    or_(
                        OperationRecovery.state.in_((WAITING, NEEDS)),
                        and_(OperationRecovery.state == CHECKING, OperationRecovery.lease_until <= now),
                    ),
                )
                .values(state=CHECKING, lease_owner=token, lease_until=now + LEASE_S, updated_at=now)
            )
            await s.commit()
        return token if cast("CursorResult[Any]", took).rowcount == 1 else None

    async def _reconcile(self, rec_id: str, token: str, now: float) -> None:
        async with self.d.db.session() as s:
            rec = await s.get(OperationRecovery, rec_id)
            if rec is None or rec.lease_owner != token:
                return
            op = await s.get(ExternalOperation, rec.operation_id)
            m = await s.get(Mission, rec.mission_id)
        if m is None or op is None or m.status in TERMINAL:
            await self._set(rec_id, token, CLOSED, "mission_ended", now)
            return
        if m.status == "paused" or await emergency_engaged(self.d, m.organization_id):
            # nothing is asked or sent while the owner has stopped the work; this does not use up a check
            await self._set(rec_id, token, WAITING, "held_while_stopped", now, next_in=delay_s(m.limits, 0))
            return
        try:
            decision, counted = await self._decide(rec, op, now)
        except Exception as exc:
            log.exception("could not check an operation", extra={"run_id": rec.mission_id})
            decision, counted = Decision("wait", "check_failed", f"{type(exc).__name__}: {exc}"), True
        await self._apply(rec_id, token, decision, counted, now)

    async def _set(
        self, rec_id: str, token: str, state: str, decision: str, now: float, *, next_in: float = 0.0
    ) -> None:
        async with self.d.db.session() as s:
            rec = await s.get(OperationRecovery, rec_id)
            if rec is None or rec.lease_owner != token:
                return
            rec.state, rec.lease_owner, rec.lease_until, rec.next_check_at = state, None, None, now + next_in
            if rec.decision != decision:
                _note(rec, decision, "", now)
            await s.commit()

    async def _decide(self, rec: OperationRecovery, op: ExternalOperation, now: float) -> tuple[Decision, bool]:
        """(what to do, whether this used one of the limited checks)."""
        # 1. the ledger may already know
        if op.status == "succeeded":
            return Decision("reuse", "confirmed_success"), False
        if op.status == "failed":
            return Decision("retry", "confirmed_failure"), False
        if op.status == "replay":
            return Decision("reuse", "owner_authorised_replay"), False
        if rec.checks >= rec.max_checks:
            return Decision("intervene", "checks_exhausted", "The outcome is still unknown after every check."), False
        # 2. ask the provider, by key, without sending anything
        async with self.d.db.session() as s:
            row = await s.get(ProviderConnection, rec.connection_id) if rec.connection_id else None
            if row is None or row.organization_id != rec.organization_id or not row.enabled:
                return Decision("wait", "connection_unavailable", "The connection is missing or disabled."), True
            try:
                conn = await self.d.build_connection(s, row)
            except ConnectionFailure as exc:
                return Decision("wait", "connection_unavailable", exc.message), True
        keys = op.transport_keys or []
        lookup = getattr(conn, "lookup", None)
        if lookup is not None and keys:
            found: OperationStatus = await lookup(keys[-1])
            decision = await self._from_provider(rec, op, found, now)
            if decision is not None:
                return decision, True
        # 3. repeating it cannot do harm
        if op.idempotency == "stateless":
            return Decision(
                "reuse", "ask_same_provider_again", "A model can be asked again without side effects."
            ), True
        if op.idempotency == "provider":
            mode, epoch = await ext.guarantee_of(conn)
            if mode == "provider" and op.epoch and epoch == op.epoch:
                return Decision("reuse", "resend_same_key", "The provider recognises this key."), True
            if mode != "provider" or epoch is None:
                return Decision("wait", "provider_cannot_vouch_now", "The provider cannot be asked right now."), True
            return Decision("intervene", "provider_keys_lost", "The provider no longer knows the earlier keys."), True
        return (
            Decision("intervene", "cannot_be_checked", "This provider cannot say what happened and cannot be asked."),
            True,
        )

    async def _from_provider(
        self, rec: OperationRecovery, op: ExternalOperation, found: OperationStatus, now: float
    ) -> Decision | None:
        """What the provider's answer allows. None: it could not be asked this way, so try the next means."""
        if found.state == "unsupported":
            return None
        if found.state == "completed":
            await ext.confirm(
                self.d.db, op.id, "succeeded", output=found.content, answered_by=rec.connection_id, note="provider"
            )
            return Decision("reuse", "confirmed_success", "The provider reports the request completed.")
        if found.state == "failed":
            await ext.confirm(self.d.db, op.id, "failed", note=found.detail or "the provider reports it failed")
            return Decision("retry", "confirmed_failure", found.detail)
        if found.state == "absent":
            same_store = op.idempotency == "provider" and op.epoch is not None and found.epoch == op.epoch
            if same_store and now - op.created_at < ABSENT_TRUSTED_S:
                return Decision("reuse", "never_received_resend_same_key", "The provider never received this key.")
            return Decision("intervene", "provider_keys_lost", "The provider has no record that can be trusted.")
        if found.state == "pending":
            return Decision("wait", "still_running", "The provider is still working on it.")
        if found.state == "unreachable":
            return Decision("wait", "provider_unreachable", found.detail)
        return Decision("wait", "provider_does_not_know", found.detail)

    async def _apply(self, rec_id: str, token: str, decision: Decision, counted: bool, now: float) -> None:
        mission_id: str | None = None
        async with self.d.db.session() as s:
            rec = await s.get(OperationRecovery, rec_id)
            if rec is None or rec.lease_owner != token or rec.state != CHECKING:
                return
            m = await s.get(Mission, rec.mission_id)
            if m is None:
                return
            rec.lease_owner = rec.lease_until = None
            rec.last_checked_at = now
            rec.checks += 1 if counted else 0
            # Read the mission again: the engine may have parked it since it was loaded. The flush holds the write
            # lock (the row lock below on PostgreSQL), so it cannot change again before this decision is committed.
            await s.flush()
            await s.refresh(m, with_for_update=True)
            if decision.action in ("reuse", "retry"):
                rec.state = RELEASED
                await self._release(s, m, rec, decision.action)
                mission_id = m.id
            elif decision.action == "wait" and rec.checks < rec.max_checks:
                rec.state, rec.next_check_at = WAITING, now + delay_s(m.limits, rec.checks)
                rec.last_error = {"code": decision.name.upper(), "message": decision.note[:500]}
            else:
                rec.state = NEEDS
                rec.last_error = {"code": decision.name.upper(), "message": decision.note[:500]}
                await audit(
                    s,
                    m.organization_id,
                    "mission.needs_intervention",
                    target_type="mission",
                    target_id=m.id,
                    details={"op": rec.operation_id, "reason": decision.name, "checks": rec.checks},
                )
            _note(rec, decision.name, decision.note, now)
            await sync_status(s, m)
            await append_event(
                s,
                organization_id=m.organization_id,
                event_type="mission.recovery",
                run_id=m.run_id,
                task_id=rec.task_id,
                source_runtime=SOURCE,
                payload={
                    "mission_id": m.id,
                    "operation_id": rec.operation_id,
                    "decision": decision.name,
                    "state": rec.state,
                    "checks": rec.checks,
                },
            )
            await s.commit()
        if mission_id:
            self.engine.kick(mission_id)

    async def _release(self, s: AsyncSession, m: Mission, rec: OperationRecovery, action: str) -> None:
        """Let the work that waited for this operation go on."""
        if rec.task_id:
            t = await s.get(Task, rec.task_id)
            if t is not None and t.status == "unresolved":
                if action == "reuse":
                    t.status, t.error = "pending", None
                    t.attempts = max(0, t.attempts - 1)  # the same attempt, so the same identity
                else:
                    await self._after_confirmed_failure(s, m, t)
        if m.status in STALLED:
            m.status = "running" if rec.task_id else "planning"
            m.pause_reason = None
            run = await s.get(Run, m.run_id) if m.run_id else None
            if run is not None:
                run.status = "running"

    async def _after_confirmed_failure(self, s: AsyncSession, m: Mission, t: Task) -> None:
        """It certainly did not happen: a normal failure, retried only if the agent's and the mission's limits allow."""
        agent = await s.get(Agent, t.assigned_agent_id) if t.assigned_agent_id else None
        spec = await load_member_spec(s, agent) if agent is not None else {}
        policy = retry_policy.effective(spec.get("retry_policy"), m.limits)
        allowed = policy.allows("provider") and t.attempts < 1 + int(m.limits.get("max_retries", 2))
        t.error = {"code": "CONFIRMED_FAILED", "message": "The uncertain request was confirmed as not done."}
        t.status = "pending" if allowed else "failed"
        if not allowed:
            t.finished_at = time.time()
        for pr in (
            await s.execute(select(PullRequest).where(PullRequest.task_id == t.id, PullRequest.status == "open"))
        ).scalars():
            pr.status = "closed"  # the next attempt opens its own

    async def _wake(self) -> None:
        """A mission whose work was released while its engine was just ending is started again."""
        async with self.d.db.session() as s:
            ids = list(
                (
                    await s.execute(
                        select(Mission.id).where(
                            Mission.status.in_(RUNNING),
                            Mission.id.in_(select(OperationRecovery.mission_id)),
                        )
                    )
                ).scalars()
            )
        for mission_id in ids:
            if not self.engine.is_live(mission_id):
                self.engine.kick(mission_id)
