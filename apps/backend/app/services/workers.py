"""In-process job queue and workers (the interface a Redis queue could implement later)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time

from sqlalchemy import select

from app.db.base import Database
from app.db.models import Mission, Run, WorkflowRun
from app.events.store import append_event
from app.runtimes.base import RunSpec
from app.runtimes.native import NativeReActRuntime

log = logging.getLogger("nexus.workers")


class WorkerPool:
    def __init__(self, db: Database, runtime: NativeReActRuntime, size: int = 2, heartbeat_s: float = 2.0) -> None:
        self.db = db
        self.runtime = runtime
        self.size = size
        self.heartbeat_s = heartbeat_s
        self.queue: asyncio.Queue[tuple[str, str]] = asyncio.Queue()
        self.heartbeats: dict[str, float] = {}
        self._tasks: list[asyncio.Task[None]] = []

    def enqueue(self, run_id: str, organization_id: str) -> None:
        self.queue.put_nowait((run_id, organization_id))

    async def start(self) -> None:
        await self.recover()
        for i in range(self.size):
            self._tasks.append(asyncio.create_task(self._worker(f"worker-{i}")))

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t
        self._tasks.clear()

    def alive(self) -> int:
        now = time.time()
        return sum(1 for ts in self.heartbeats.values() if now - ts < self.heartbeat_s * 5)

    async def recover(self) -> int:
        """After a restart: queued runs go back in the queue; interrupted runs are paused (resumable), never lost."""
        paused = 0
        async with self.db.session() as s:
            rows = (
                (
                    await s.execute(
                        select(Run).where(
                            Run.status.in_(("queued", "running", "waiting_approval")),
                            Run.id.not_in(select(WorkflowRun.run_id)),  # the workflow engine recovers its own
                            Run.id.not_in(select(Mission.run_id).where(Mission.run_id.is_not(None))),  # and so does
                            # the workforce engine
                        )
                    )
                )
                .scalars()
                .all()
            )
            for run in rows:
                if run.status == "queued":
                    self.enqueue(run.id, run.organization_id)
                    continue
                run.status = "paused"
                await append_event(
                    s,
                    organization_id=run.organization_id,
                    event_type="run.paused",
                    run_id=run.id,
                    agent_id=run.agent_id,
                    payload={"reason": "worker_restart"},
                )
                paused += 1
            await s.commit()
        if paused:
            log.info("recovered interrupted runs", extra={"paused": paused})
        return paused

    async def _worker(self, name: str) -> None:
        while True:
            self.heartbeats[name] = time.time()
            try:
                run_id, org = await asyncio.wait_for(self.queue.get(), self.heartbeat_s)
            except TimeoutError:
                continue
            try:
                handle = await self.runtime.start(RunSpec(run_id=run_id, organization_id=org))
                while not handle.task.done():
                    self.heartbeats[name] = time.time()
                    await asyncio.wait({handle.task}, timeout=self.heartbeat_s)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("worker error", extra={"run_id": run_id})
