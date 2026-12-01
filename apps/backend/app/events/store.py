"""Outbox + in-process bus.

``append_event`` writes the event row in the caller's transaction (so it commits or rolls back with the state
change) and queues it on the session. It reaches the bus only after a successful commit.
High-frequency stream events are published through ``publish_ephemeral`` and are not stored one by one.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.ids import new_id
from app.core.redact import redact
from app.db.models import Event, Run

from .generated import PAYLOAD_MODELS

SUBSCRIBER_QUEUE = 2000


class UnknownEventType(ValueError):
    pass


def _iso(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, tz=dt.UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def to_wire(ev: Event) -> dict[str, Any]:
    return {
        "seq": ev.id,
        "event_id": ev.event_id,
        "event_version": ev.event_version,
        "organization_id": ev.organization_id,
        "run_id": ev.run_id,
        "task_id": ev.task_id,
        "agent_id": ev.agent_id,
        "correlation_id": ev.correlation_id,
        "sequence": ev.sequence,
        "event_type": ev.event_type,
        "timestamp": _iso(ev.created_at),
        "source_runtime": ev.source_runtime,
        "payload": ev.payload,
    }


class EventBus:
    def __init__(self) -> None:
        self._subs: set[tuple[str, asyncio.Queue[dict[str, Any] | None]]] = set()
        self.listeners: list[Callable[[dict[str, Any]], None]] = []  # in-process reactions to published events

    @asynccontextmanager
    async def subscribe(self, organization_id: str) -> AsyncIterator[asyncio.Queue[dict[str, Any] | None]]:
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(SUBSCRIBER_QUEUE)
        entry = (organization_id, queue)
        self._subs.add(entry)
        try:
            yield queue
        finally:
            self._subs.discard(entry)

    def publish(self, organization_id: str, wire: dict[str, Any]) -> None:
        for listener in self.listeners:
            listener(wire)
        for org, queue in list(self._subs):
            if org != organization_id:
                continue
            try:
                queue.put_nowait(wire)
            except asyncio.QueueFull:
                # A client that cannot keep up is told to resync from its last seq (it replays from the DB).
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
                queue.put_nowait({"event_type": "stream.overflow", "seq": None})


def validate_payload(event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    model = PAYLOAD_MODELS.get(event_type)
    if model is None:
        raise UnknownEventType(event_type)
    return redact(model.model_validate(payload).model_dump(mode="json"))  # type: ignore[no-any-return]


async def append_event(
    session: AsyncSession,
    *,
    organization_id: str,
    event_type: str,
    payload: dict[str, Any],
    run_id: str | None = None,
    agent_id: str | None = None,
    correlation_id: str | None = None,
    source_runtime: str = "native",
    task_id: str | None = None,
) -> Event:
    clean = validate_payload(event_type, payload)
    sequence = 0
    if run_id is not None:
        result = await session.execute(
            update(Run).where(Run.id == run_id).values(last_sequence=Run.last_sequence + 1).returning(Run.last_sequence)
        )
        sequence = int(result.scalar_one())
    ev = Event(
        event_id=new_id("evt"),
        organization_id=organization_id,
        run_id=run_id,
        task_id=task_id,
        agent_id=agent_id,
        correlation_id=correlation_id or run_id,
        sequence=sequence,
        event_type=event_type,
        source_runtime=source_runtime,
        payload=clean,
    )
    session.add(ev)
    await session.flush()
    session.sync_session.info.setdefault("pending_events", []).append(ev)
    return ev


def publish_ephemeral(
    bus: EventBus,
    *,
    organization_id: str,
    event_type: str,
    payload: dict[str, Any],
    run_id: str,
    agent_id: str | None,
    source_runtime: str = "native",
    task_id: str | None = None,
) -> None:
    """Send a high-frequency event to live clients without persisting it (``seq`` is null)."""
    clean = validate_payload(event_type, payload)
    bus.publish(
        organization_id,
        {
            "seq": None,
            "event_id": new_id("evt"),
            "event_version": 1,
            "organization_id": organization_id,
            "run_id": run_id,
            "task_id": task_id,
            "agent_id": agent_id,
            "correlation_id": run_id,
            "sequence": 0,
            "event_type": event_type,
            "timestamp": _iso(dt.datetime.now(tz=dt.UTC).timestamp()),
            "source_runtime": source_runtime,
            "payload": clean,
        },
    )


async def events_after(
    session: AsyncSession, organization_id: str, after: int, run_id: str | None = None, limit: int = 1000
) -> list[Event]:
    stmt = select(Event).where(Event.organization_id == organization_id, Event.id > after)
    if run_id:
        stmt = stmt.where(Event.run_id == run_id)
    return list((await session.execute(stmt.order_by(Event.id).limit(limit))).scalars())


_installed = False


def install_publisher() -> None:
    """Publish queued events to the session's bus after a commit; drop them after a rollback (idempotent)."""
    global _installed
    if _installed:
        return
    _installed = True
    from sqlalchemy import event

    @event.listens_for(Session, "after_commit")
    def _after_commit(sess: Session) -> None:
        pending: list[Event] = sess.info.pop("pending_events", [])
        bus: EventBus | None = sess.info.get("bus")
        if bus is None:
            return
        for ev in pending:
            bus.publish(ev.organization_id, to_wire(ev))

    @event.listens_for(Session, "after_soft_rollback")
    def _after_rollback(sess: Session, _previous: Any) -> None:
        sess.info.pop("pending_events", None)
