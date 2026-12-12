"""The ledger of external operations: what was sent out, how many times, and what is known about the result.

Some actions leave NEXUS and cannot be taken back: a shell command that changed something, a message posted into a
browser chat, an MCP call. When one of them ends in doubt (a timeout, a dropped link, a crash after it started) the
outcome is UNKNOWN, and an unknown outcome is never repeated by guessing:

* ``succeeded``  confirmed done. Asking again gives the recorded result (until its caller has used it).
* ``failed``     confirmed NOT done (the tool refused, the provider rejected it). Trying again is safe.
* ``unknown``    it may have happened. It is repeated only when the provider itself guarantees that a repeat with the
                 same key is not a second delivery (``idempotency = "provider"``, e.g. the browser bridge) or when
                 repeating cannot do harm (``"stateless"``: asking a model again). Otherwise it is blocked until the
                 owner says what really happened.

Providers are treated by what they really support; nothing here assumes idempotency.
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, cast

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Executable

from app.core.ids import new_id
from app.core.rbac import AuthContext, require
from app.db.base import Database
from app.db.models import ExternalOperation, Task

from .audit import audit
from .errors import AppError, NotFound

SAFE_TO_REPEAT = ("provider", "stateless")
MAX_STORED = 60_000
MAX_HISTORY = 50


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:32]


@dataclass
class Begin:
    # run | replay | blocked | confirmed (the owner says it was done; its result was never recorded)
    # | conflict (this key was used for a different input: nothing may run under it)
    action: str
    id: str
    attempts: int
    output: Any = None
    # Every key this operation was already sent under, in order. A caller picks its next transport key from outside
    # this list; and ``resume_key`` is the key an interrupted or uncertain attempt used, which is the ONLY key a
    # resend of that attempt may use (a different one would be a second, unrecognisable delivery).
    transport_keys: list[str] = field(default_factory=list)
    resume_key: str | None = None


def _history(row: ExternalOperation, status: str, note: str = "", **extra: Any) -> list[dict[str, Any]]:
    entry = {"at": time.time(), "attempt": row.attempts, "status": status, "note": note, **extra}
    items = [*(row.history or []), entry]
    return items if len(items) <= MAX_HISTORY else [items[0], *items[-(MAX_HISTORY - 1) :]]  # the first entry stays


def _note(row: ExternalOperation, status: str, note: str = "") -> None:
    row.history = _history(row, status, note)
    row.status, row.updated_at = status, time.time()


def _uninterruptible[**P, R](fn: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
    """A ledger write is never torn in half by a cancellation (a shutdown, a stop): it finishes, then the caller is
    cancelled. A write cut off mid-statement leaves a half-closed database connection and can leave the record in a
    state nobody wrote."""

    @functools.wraps(fn)
    async def run(*args: P.args, **kwargs: P.kwargs) -> R:
        return await asyncio.shield(asyncio.ensure_future(fn(*args, **kwargs)))

    return run


@_uninterruptible
async def begin(
    db: Database,
    *,
    organization_id: str,
    key: str,
    kind: str,
    target: str,
    idempotency: str,
    epoch: str | None = None,
    agent_id: str | None = None,
    run_id: str | None = None,
    mission_id: str | None = None,
    task_id: str | None = None,
    input_value: Any = None,
    request_text: str | None = None,
) -> Begin:
    """Record that an attempt is about to happen, or say that it must not happen (again).

    ``epoch`` identifies the provider's key store (the bridge's). If it is not the one the first attempt used, the
    provider has lost the keys it knew, so a repeat is no longer recognised: the operation is treated as unsafe.

    Safe under concurrency: the row is created under a unique constraint (the loser reads the winner's row), and every
    state change is a compare-and-set on the state that was read, so two callers can never both take the same step."""
    wanted = digest(input_value)
    for _ in range(8):
        async with db.session() as s:
            row = (
                await s.execute(
                    select(ExternalOperation).where(
                        ExternalOperation.organization_id == organization_id, ExternalOperation.op_key == key
                    )
                )
            ).scalar_one_or_none()
            if row is None:
                new = ExternalOperation(
                    id=new_id("xop"),
                    organization_id=organization_id,
                    op_key=key,
                    kind=kind,
                    target=target[:200],
                    agent_id=agent_id,
                    run_id=run_id,
                    mission_id=mission_id,
                    task_id=task_id,
                    status="started",
                    idempotency=idempotency,
                    attempts=1,
                    input_digest=wanted,
                    epoch=epoch,
                    transport_keys=[],
                    request=request_text,
                    history=[{"at": time.time(), "attempt": 1, "status": "started", "note": "", "epoch": epoch}],
                )
                s.add(new)
                try:
                    await s.commit()
                except IntegrityError:  # somebody created it first: read it and decide on what is really there
                    await s.rollback()
                    continue
                return Begin("run", new.id, 1)
            if row.input_digest and row.input_digest != wanted:
                await audit(
                    s,
                    organization_id,
                    "external_op.key_conflict",
                    agent_id=agent_id,
                    target_type=kind,
                    target_id=target,
                    details={"op": row.id, "key": key},
                )
                await s.commit()
                return Begin("conflict", row.id, row.attempts)
            used = list(row.transport_keys or [])
            if confirmed_without_result(row):
                return Begin("confirmed", row.id, row.attempts, row.output, used)  # done for good
            if row.status == "succeeded" and not row.settled:
                return Begin("replay", row.id, row.attempts, row.output, used)  # done; nobody used the result yet
            first_epoch = row.epoch or ((row.history or [{}])[0] or {}).get("epoch")
            keys_lost = bool(
                row.idempotency == "provider"
                and first_epoch
                and first_epoch != epoch
                and row.status in ("started", "unknown")
            )
            if row.status in ("started", "unknown") and (idempotency not in SAFE_TO_REPEAT or keys_lost):
                if row.status == "started":  # interrupted while running: whether it finished is not known
                    moved = await _cas(
                        s,
                        update(ExternalOperation)
                        .where(ExternalOperation.id == row.id, ExternalOperation.status == "started")
                        .values(
                            status="unknown",
                            updated_at=time.time(),
                            history=_history(row, "unknown", "interrupted while running; outcome not recorded"),
                        ),
                    )
                    if moved == 0:  # it changed while we looked: look again
                        await s.rollback()
                        continue
                    await audit(
                        s,
                        organization_id,
                        "external_op.unknown",
                        agent_id=agent_id,
                        target_type=kind,
                        target_id=target,
                        details={"op": row.id, "key": key},
                    )
                await s.commit()
                return Begin("blocked", row.id, row.attempts, transport_keys=used)
            replay = row.status == "replay"
            seen_status, seen_attempts = row.status, row.attempts  # the session's object changes after the UPDATE below
            # an attempt that was in flight or uncertain must be repeated under the key it used
            resume = used[-1] if used and row.status in ("started", "unknown") else None
            note = "replay authorised by the owner: dispatching once more" if replay else "attempt again"
            took = await _cas(
                s,
                update(ExternalOperation)
                .where(
                    ExternalOperation.id == row.id,
                    ExternalOperation.status == seen_status,
                    ExternalOperation.attempts == seen_attempts,
                )
                .values(
                    attempts=seen_attempts + 1,
                    settled=False,
                    resolved_by=None,  # the owner's decision is used up by this dispatch (history and audit keep it)
                    request=request_text,
                    status="started",
                    updated_at=time.time(),
                    history=_history(
                        row, "started", note + (f" (same key {resume})" if resume else ""), attempt=seen_attempts + 1
                    ),
                ),
            )
            if took == 0:  # another caller took this step first
                await s.rollback()
                continue
            await s.commit()
            return Begin("run", row.id, seen_attempts + 1, transport_keys=used, resume_key=resume)
    raise AppError("ledger_busy", "The operation ledger kept changing under this key; try again.", 503)


async def _cas(s: AsyncSession, stmt: Executable) -> int:
    """Run an UPDATE ... WHERE <the state we read>; the number of rows it changed (0: somebody else got there)."""
    return int(cast("CursorResult[Any]", await s.execute(stmt)).rowcount)


@_uninterruptible
async def of_replaced_tasks(
    db: Database, *, organization_id: str, run_id: str, task_id: str, target: str, input_value: Any
) -> list[tuple[str, Any]]:
    """What the tasks that a replan replaced already did with this very tool and input, oldest first, as
    (status, output). A replacement task has a new identity, so without this it would do the action a second time."""
    async with db.session() as s:
        task = await s.get(Task, task_id)
        if task is None:
            return []
        replaced = (
            await s.execute(select(Task.id).where(Task.mission_id == task.mission_id, Task.status == "replaced"))
        ).scalars()
        prefixes = [f"tool:{run_id}:{t}:" for t in replaced]
        if not prefixes:
            return []
        rows = (
            await s.execute(
                select(ExternalOperation)
                .where(
                    ExternalOperation.organization_id == organization_id,
                    ExternalOperation.run_id == run_id,
                    ExternalOperation.kind == "tool_call",
                    ExternalOperation.target == target,
                    ExternalOperation.input_digest == digest(input_value),
                    ExternalOperation.status.in_(("succeeded", "started", "unknown")),
                )
                .order_by(ExternalOperation.created_at)
            )
        ).scalars()
        return [(r.status, r.output) for r in rows if r.op_key.startswith(tuple(prefixes))]


async def note_sent(db: Database, *, organization_id: str, key: str, transport_key: str | None) -> None:
    """Write down the key an attempt is REALLY being sent under, before it is sent."""
    if transport_key is None:
        return
    async with db.session() as s:
        row = (
            await s.execute(
                select(ExternalOperation).where(
                    ExternalOperation.organization_id == organization_id, ExternalOperation.op_key == key
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return
        keys = list(row.transport_keys or [])
        if not keys or keys[-1] != transport_key:
            keys.append(transport_key)
        row.transport_keys = keys[-20:]
        row.history = _history(row, row.status, f"sending under key {transport_key}", transport_key=transport_key)
        await s.commit()


@_uninterruptible
async def finish(
    db: Database,
    *,
    organization_id: str,
    key: str,
    status: str,
    output: Any = None,
    error: dict[str, Any] | None = None,
    note: str = "",
    agent_id: str | None = None,
    answered_by: str | None = None,
) -> None:
    """Record what is known now: succeeded, failed (confirmed not done) or unknown (may have happened)."""
    assert status in ("succeeded", "failed", "unknown")
    async with db.session() as s:
        row = (
            await s.execute(
                select(ExternalOperation).where(
                    ExternalOperation.organization_id == organization_id, ExternalOperation.op_key == key
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return
        if status == "succeeded":
            row.output = _clip(output)
            row.output_chars = len(output.strip()) if isinstance(output, str) else (0 if output is None else 1)
            row.settled = False  # nobody has used this answer yet
        if status == "failed":
            row.request = None  # confirmed not done: there is nothing to repeat
        row.answered_by = answered_by if status == "succeeded" else None
        row.error = error
        _note(row, status, note or (error or {}).get("message", ""))
        if status == "unknown":
            await audit(
                s,
                organization_id,
                "external_op.unknown",
                agent_id=agent_id or row.agent_id,
                target_type=row.kind,
                target_id=row.target,
                details={"op": row.id, "key": key, "reason": note or (error or {}).get("code", "")},
            )
        await s.commit()


@_uninterruptible
async def settle(db: Database, *, organization_id: str, key: str) -> None:
    """The caller has used the recorded success: a later request with the same key is a new attempt, not a replay."""
    async with db.session() as s:
        row = (
            await s.execute(
                select(ExternalOperation).where(
                    ExternalOperation.organization_id == organization_id, ExternalOperation.op_key == key
                )
            )
        ).scalar_one_or_none()
        if row is not None and not row.settled and not row.resolved_by:  # an owner's resolution is never "used up"
            row.settled = True
            if row.status == "succeeded":
                row.request = None
            await s.commit()


@_uninterruptible
async def confirm(
    db: Database,
    op_id: str,
    status: str,
    *,
    output: str = "",
    answered_by: str | None = None,
    note: str = "",
) -> bool:
    """Record what a reconciliation found out about an operation that is still in doubt. Never overwrites a result
    or an owner's decision that arrived in the meantime."""
    assert status in ("succeeded", "failed")
    async with db.session() as s:
        row = await s.get(ExternalOperation, op_id)
        if row is None or row.status not in ("started", "unknown"):
            return False
        values: dict[str, Any] = {
            "status": status,
            "updated_at": time.time(),
            "history": _history(row, status, f"reconciled: {note}"[:300]),
            "settled": False,
        }
        if status == "succeeded":
            values |= {"output": _clip(output), "output_chars": len(output.strip()), "answered_by": answered_by}
            values |= {"error": None}
        else:
            values |= {"request": None, "error": {"code": "CONFIRMED_FAILED", "message": note[:300]}}
        moved = await _cas(
            s,
            update(ExternalOperation)
            .where(ExternalOperation.id == row.id, ExternalOperation.status == row.status)
            .values(**values),
        )
        if moved:
            await audit(
                s,
                row.organization_id,
                "external_op.reconciled",
                agent_id=row.agent_id,
                target_type=row.kind,
                target_id=row.target,
                details={"op": row.id, "outcome": status, "note": note[:300]},
            )
        await s.commit()
        return bool(moved)


def _clip(value: Any) -> Any:
    text = json.dumps(value, default=str)
    if len(text) <= MAX_STORED:
        return value
    return {"truncated": True, "preview": text[:MAX_STORED]}


def view(r: ExternalOperation) -> dict[str, Any]:
    return {
        "id": r.id,
        "key": r.op_key,
        "kind": r.kind,
        "target": r.target,
        "answered_by": r.answered_by,
        "agent_id": r.agent_id,
        "run_id": r.run_id,
        "mission_id": r.mission_id,
        "task_id": r.task_id,
        "status": r.status,
        "idempotency": r.idempotency,
        "attempts": r.attempts,
        "settled": r.settled,
        "error": r.error,
        "history": r.history,
        "resolved_by": r.resolved_by,
        "epoch": r.epoch,
        "transport_keys": r.transport_keys or [],  # the keys it was really sent under, in order
        "result_recorded": r.output_chars > 0,  # whether an answer text exists (the text itself is not listed)
        "created_at": r.created_at,
        "updated_at": r.updated_at,
    }


async def list_operations(
    session: AsyncSession,
    ctx: AuthContext,
    *,
    status: str | None = None,
    mission_id: str | None = None,
    run_id: str | None = None,
    limit: int = 100,
) -> list[ExternalOperation]:
    require(ctx, "runs:read")
    stmt = select(ExternalOperation).where(ExternalOperation.organization_id == ctx.organization_id)
    if status:
        stmt = stmt.where(ExternalOperation.status == status)
    if mission_id:
        stmt = stmt.where(ExternalOperation.mission_id == mission_id)
    if run_id:
        stmt = stmt.where(ExternalOperation.run_id == run_id)
    rows = await session.execute(stmt.order_by(ExternalOperation.updated_at.desc()).limit(max(1, min(limit, 500))))
    return list(rows.scalars())


def confirmed_without_result(row: ExternalOperation) -> bool:
    """The owner confirmed this operation happened but nothing recorded what it returned."""
    return bool(
        row.status == "succeeded"
        and row.resolved_by
        and isinstance(row.output, dict)
        and row.output.get("result_unavailable")
    )


MIN_NOTE = 10  # characters of a real explanation ("checked the file: it exists"), not "ok"
MIN_REPLAY_NOTE = 25


async def resolve(
    session: AsyncSession,
    ctx: AuthContext,
    op_id: str,
    outcome: str,
    note: str = "",
    *,
    result: str | None = None,
    confirm_replay: bool = False,
) -> ExternalOperation:
    """The owner says what really happened to an operation whose outcome was unknown. Three different things:

    * ``succeeded``  it DID happen. Never dispatched again. A model's answer is only kept if the owner supplies it
                     (``result``); otherwise the record honestly says the result is unavailable.
    * ``failed``     it did NOT happen (checked). A later attempt is a normal first attempt.
    * ``replay``     nobody can tell, and the owner accepts the risk of a second delivery. Needs ``confirm_replay`` and
                     a longer note, allows exactly ONE more dispatch, and is audited as a risk acceptance.
    """
    require(ctx, "settings:write")
    if outcome not in ("succeeded", "failed", "replay"):
        raise AppError("invalid_outcome", "The outcome must be succeeded, failed or replay.", 422)
    row = await session.get(ExternalOperation, op_id)
    if row is None or row.organization_id != ctx.organization_id:
        raise NotFound("Operation")
    if row.status != "unknown":
        raise AppError("not_unknown", "Only an operation whose outcome is unknown can be resolved.", 409)
    risky = row.kind == "tool_call" or row.idempotency == "none"
    text = " ".join(note.split())
    if (risky or outcome == "replay") and len(text) < (MIN_REPLAY_NOTE if outcome == "replay" else MIN_NOTE):
        need = MIN_REPLAY_NOTE if outcome == "replay" else MIN_NOTE
        raise AppError("note_required", f"Explain what you checked (at least {need} characters).", 422)
    if outcome == "replay" and not confirm_replay:
        raise AppError(
            "replay_not_confirmed",
            "Replaying may deliver the action twice. Send confirm_replay=true to accept that risk.",
            422,
        )
    if result is not None and (outcome != "succeeded" or row.kind != "model_call"):
        raise AppError("result_not_allowed", "A result can only be given for a succeeded model call.", 422)
    if outcome == "succeeded":
        row.output = (
            result[:MAX_STORED]
            if result is not None and result.strip()
            else {"resolved_by_owner": True, "result_unavailable": True, "note": text[:500]}
        )
    row.resolved_by = ctx.user_id
    row.settled = False
    _note(row, outcome, f"owner: {text[:300]}")
    await audit(
        session,
        ctx.organization_id,
        "external_op.replay_authorized" if outcome == "replay" else "external_op.resolve",
        user_id=ctx.user_id,
        target_type=row.kind,
        target_id=row.target,
        details={"op": row.id, "outcome": outcome, "result_supplied": result is not None, "note": text[:300]},
    )
    await session.commit()
    return row


def unused_key(key: str, used: list[str]) -> str:
    """The first of key, key:r1, key:r2 ... that this operation was never sent under."""
    if key not in used:
        return key
    n = 1
    while f"{key}:r{n}" in used:
        n += 1
    return f"{key}:r{n}"


async def guarantee_of(conn: Any) -> tuple[str, str | None]:
    """What one connection promises about a repeated request: (stateless | provider | none, store epoch)."""
    ask = getattr(conn, "guarantee", None)
    if ask is not None:
        mode, epoch = await ask()
        return str(mode), epoch
    return {"idempotent_key": "provider", "stateless": "stateless"}.get(
        str(getattr(conn, "delivery", "unsafe")), "none"
    ), None
