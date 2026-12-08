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

import hashlib
import json
import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.core.rbac import AuthContext, require
from app.db.base import Database
from app.db.models import ExternalOperation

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


def _note(row: ExternalOperation, status: str, note: str = "") -> None:
    row.history = [*(row.history or []), {"at": time.time(), "attempt": row.attempts, "status": status, "note": note}][
        -MAX_HISTORY:
    ]
    row.status, row.updated_at = status, time.time()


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
) -> Begin:
    """Record that an attempt is about to happen, or say that it must not happen (again).

    ``epoch`` identifies the provider's key store (the bridge's). If it is not the one the first attempt used, the
    provider has lost the keys it knew, so a repeat is no longer recognised: the operation is treated as unsafe."""
    async with db.session() as s:
        row = (
            await s.execute(
                select(ExternalOperation).where(
                    ExternalOperation.organization_id == organization_id, ExternalOperation.op_key == key
                )
            )
        ).scalar_one_or_none()
        if row is None:
            row = ExternalOperation(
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
                input_digest=digest(input_value),
                history=[{"at": time.time(), "attempt": 1, "status": "started", "note": "", "epoch": epoch}],
            )
            s.add(row)
            await s.commit()
            return Begin("run", row.id, 1)
        if row.input_digest and row.input_digest != digest(input_value):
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
        if confirmed_without_result(row):
            return Begin("confirmed", row.id, row.attempts, row.output)  # done for good: never dispatched again
        if row.status == "succeeded" and not row.settled:
            return Begin("replay", row.id, row.attempts, row.output)  # done, and nobody has used the result yet
        first_epoch = ((row.history or [{}])[0] or {}).get("epoch")
        keys_lost = bool(
            row.idempotency == "provider"
            and first_epoch
            and first_epoch != epoch
            and row.status in ("started", "unknown")
        )
        if row.status in ("started", "unknown") and (idempotency not in SAFE_TO_REPEAT or keys_lost):
            if row.status == "started":  # interrupted while running: whether it finished is not known
                _note(row, "unknown", "interrupted while running; outcome not recorded")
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
            return Begin("blocked", row.id, row.attempts)
        row.attempts += 1
        row.settled = False
        row.resolved_by = None  # the owner's decision is used up by this dispatch (it stays in history and audit)
        if row.status == "replay":  # the owner authorised exactly this one more dispatch
            _note(row, "started", "replay authorised by the owner: dispatching once more")
        else:
            _note(row, "started", "attempt again" + (" (same key)" if row.idempotency == "provider" else ""))
        await s.commit()
        return Begin("run", row.id, row.attempts)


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
            await s.commit()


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
