"""The scheduler: all state is in the database, so schedules survive restarts.

A schedule that was due while the application was off fires **once** at startup; missed occurrences are not replayed.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.db.base import Database
from app.db.models import Run, Schedule, ScheduleRun
from app.services.notifications import notify

from .timing import next_after

log = logging.getLogger("nexus.schedules")
# starts the target on behalf of the schedule's creator and returns the new run id
Launch = Callable[[Schedule], Awaitable[str]]
Periodic = Callable[[], Awaitable[None]]


class Scheduler:
    def __init__(self, db: Database, launch: Launch, tick_s: float = 1.0) -> None:
        self.db, self.launch, self.tick_s = db, launch, tick_s
        self.periodic: list[tuple[float, Periodic]] = []  # (every seconds, job)
        self._last: dict[int, float] = {}
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
                for i, (every, job) in enumerate(self.periodic):
                    if time.monotonic() - self._last.get(i, 0.0) >= every:
                        self._last[i] = time.monotonic()
                        await job()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("scheduler tick failed")
            await asyncio.sleep(self.tick_s)

    async def tick(self, now: float | None = None) -> None:
        now = now or time.time()
        await self._claim_due(now)
        await self._start_pending(now)
        await self._collect(now)

    async def _claim_due(self, now: float) -> None:
        async with self.db.session() as s:
            due = (
                (await s.execute(select(Schedule).where(Schedule.enabled.is_(True), Schedule.next_run_at <= now)))
                .scalars()
                .all()
            )
            for row in due:
                count = row.run_count + 1
                following = next_after(row.kind, row.cron, row.interval_s, row.timezone, row.start_at, row.end_at, now)
                if row.kind == "once" or (row.max_runs is not None and count >= row.max_runs):
                    following = None
                # the condition makes the claim happen once even if two processes look at the same time
                claimed = await s.execute(
                    update(Schedule)
                    .where(Schedule.id == row.id, Schedule.next_run_at == row.next_run_at)
                    .values(next_run_at=following, run_count=count, enabled=following is not None)
                    .returning(Schedule.id)
                )
                if claimed.scalar_one_or_none() is None:
                    continue
                s.add(self._attempt(row, 1, now))
            await s.commit()

    def _attempt(self, row: Schedule, attempt: int, due_at: float) -> ScheduleRun:
        return ScheduleRun(
            id=new_id("srun"),
            organization_id=row.organization_id,
            schedule_id=row.id,
            attempt=attempt,
            status="retry",
            due_at=due_at,
        )

    async def _start_pending(self, now: float) -> None:
        async with self.db.session() as s:
            waiting = (
                (await s.execute(select(ScheduleRun).where(ScheduleRun.status == "retry", ScheduleRun.due_at <= now)))
                .scalars()
                .all()
            )
        for item in waiting:
            async with self.db.session() as s:
                schedule = await s.get(Schedule, item.schedule_id)
            if schedule is None:
                continue
            try:
                run_id, error = await self.launch(schedule), ""
            except Exception as exc:  # recorded on the schedule, shown to the owner
                run_id, error = None, str(exc)[:500] or type(exc).__name__
            async with self.db.session() as s:
                row = await s.get(ScheduleRun, item.id)
                if row is None:
                    continue
                row.run_id, row.status = run_id, "running" if run_id else "failed"
                if error:
                    row.error = error
                    await self._failed(s, schedule, row, now)
                await s.commit()

    async def _collect(self, now: float) -> None:
        async with self.db.session() as s:
            rows = (
                await s.execute(
                    select(ScheduleRun, Run)
                    .join(Run, Run.id == ScheduleRun.run_id)
                    .where(ScheduleRun.status == "running", Run.status.in_(("completed", "failed", "cancelled")))
                )
            ).all()
            for item, run in rows:
                item.status = "completed" if run.status == "completed" else "failed"
                if item.status == "failed":
                    item.error = str((run.error or {}).get("message") or run.status)[:500]
                    schedule = await s.get(Schedule, item.schedule_id)
                    if schedule is not None and run.status == "failed":
                        await self._failed(s, schedule, item, now)
            await s.commit()

    async def _failed(self, session: AsyncSession, schedule: Schedule, item: ScheduleRun, now: float) -> None:
        if item.attempt <= schedule.retry_max:
            session.add(self._attempt(schedule, item.attempt + 1, now + schedule.retry_delay_s))
        elif schedule.notify_on_failure:
            await notify(
                session,
                schedule.organization_id,
                "schedule_failed",
                {"name": schedule.name, "error": item.error[:200], "attempts": item.attempt},
                "/schedules",
            )
