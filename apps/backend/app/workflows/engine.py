"""Runs workflow graphs with LangGraph, checkpointed in the platform database.

The ``runs`` row and the ``events`` table stay the sources of truth for what the owner sees; LangGraph's
checkpoint tables live in the same database and hold only the graph position and node outputs.
A run waiting for approval holds no work, so it survives a restart and continues after the decision.
A run that was executing during a restart is paused; the owner resumes it from the last checkpoint.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.errors import GraphBubbleUp
from langgraph.types import Command
from sqlalchemy import select, update

from app.db.models import Approval, Run, WorkflowRun
from app.events.store import append_event
from app.services.approvals import ApprovalHub

from .compiler import compile_graph
from .nodes import NodeContext, NodeError, NodeServices, execute_node

log = logging.getLogger("nexus.workflows")
SOURCE = "langgraph"
PREVIEW = 500
TERMINAL = ("completed", "failed", "cancelled")


@asynccontextmanager
async def open_checkpointer(db_url: str) -> AsyncIterator[BaseCheckpointSaver[str]]:
    """LangGraph's checkpointer on the same database as everything else (its tables are created on first use)."""
    if db_url.startswith("sqlite"):
        import aiosqlite
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

        async with aiosqlite.connect(db_url.split(":///", 1)[1]) as conn:
            await conn.execute("PRAGMA busy_timeout=5000")
            saver = AsyncSqliteSaver(conn)
            await saver.setup()
            yield saver
    else:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        async with AsyncPostgresSaver.from_conn_string(
            db_url.replace("postgresql+psycopg://", "postgresql://", 1)
        ) as pg:
            await pg.setup()
            yield pg


def _preview(value: Any) -> str:
    text = value if isinstance(value, str) else repr(value)
    return text if len(text) <= PREVIEW else text[:PREVIEW] + "…"


class WorkflowEngine:
    def __init__(self, services: NodeServices, hub: ApprovalHub) -> None:
        self.services = services
        self.db = services.db
        self.hub = hub
        self.checkpointer: BaseCheckpointSaver[str] | None = None
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._cancel_requested: set[str] = set()
        self._orgs: dict[str, str] = {}
        self._agents: dict[str, set[str]] = {}

    # ------------------------------------------------------------------ control
    def is_live(self, run_id: str) -> bool:
        task = self._tasks.get(run_id)
        return task is not None and not task.done()

    def kick(self, run_id: str) -> None:
        if not self.is_live(run_id):
            self._tasks[run_id] = asyncio.create_task(self._guard(run_id))

    async def cancel(self, run_id: str, reason: str = "cancelled by the owner") -> None:
        task = self._tasks.get(run_id)
        if task is not None and not task.done():
            self._cancel_requested.add(run_id)
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await self._cancel_missions(run_id)
        await self._finish_cancel(run_id, reason)

    async def _cancel_missions(self, run_id: str) -> None:
        """Missions started by this run's Team nodes end with it."""
        async with self.db.session() as s:
            row = await s.get(WorkflowRun, run_id)
        for record in (row.nodes if row else {}).values():
            if record.get("mission_id"):
                await self.services.cancel_mission(str(record["mission_id"]))

    async def cancel_org(self, organization_id: str) -> int:
        async with self.db.session() as s:
            ids = list(
                (
                    await s.execute(
                        select(Run.id)
                        .join(WorkflowRun, WorkflowRun.run_id == Run.id)
                        .where(Run.organization_id == organization_id, Run.status.not_in((*TERMINAL, "paused")))
                    )
                ).scalars()
            )
        for run_id in ids:
            await self.cancel(run_id, "emergency stop")
        return len(ids)

    async def cancel_agent(self, agent_id: str) -> int:
        ids = [r for r, agents in self._agents.items() if agent_id in agents and self.is_live(r)]
        for run_id in ids:
            await self.cancel(run_id, "agent stopped")
        return len(ids)

    async def recover(self) -> None:
        """After a restart: waiting runs wait again, queued runs start, interrupted runs are paused (resumable)."""
        async with self.db.session() as s:
            rows = (
                await s.execute(
                    select(Run)
                    .join(WorkflowRun, WorkflowRun.run_id == Run.id)
                    .where(Run.status.in_(("queued", "running", "waiting_approval")))
                )
            ).scalars()
            restart: list[str] = []
            for run in rows:
                if run.status != "running":
                    restart.append(run.id)
                    continue
                run.status = "paused"
                await append_event(
                    s,
                    organization_id=run.organization_id,
                    event_type="run.paused",
                    run_id=run.id,
                    payload={"reason": "worker_restart"},
                    source_runtime=SOURCE,
                )
            await s.commit()
        for run_id in restart:
            self.kick(run_id)

    async def shutdown(self) -> None:
        tasks = list(self._tasks.values())
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(BaseException):  # shutting down
                await t
        self._tasks.clear()

    # ------------------------------------------------------------------ persistence
    def _lock(self, run_id: str) -> asyncio.Lock:
        return self._locks.setdefault(run_id, asyncio.Lock())

    async def _run_tx(
        self,
        run_id: str,
        events: list[tuple[str, dict[str, Any]]],
        **values: Any,
    ) -> None:
        """Change the run row and append its events in one transaction. Finished runs are never changed again."""
        async with self._lock(run_id), self.db.session() as s:
            result = await s.execute(
                update(Run)
                .where(Run.id == run_id, Run.status.not_in(TERMINAL))
                .values(heartbeat_at=time.time(), **values)
                .returning(Run.organization_id)
            )
            org = result.scalar_one_or_none()
            if org is None:
                return
            for event_type, payload in events:
                await append_event(
                    s, organization_id=org, event_type=event_type, payload=payload, run_id=run_id, source_runtime=SOURCE
                )
            await s.commit()

    async def _save_node(
        self,
        run_id: str,
        node: dict[str, Any],
        *,
        events: list[tuple[str, dict[str, Any]]] | None = None,
        extra: Callable[[Any], Any] | None = None,
        **changes: Any,
    ) -> dict[str, Any]:
        nid = node["id"]
        base = {"node_id": nid, "node_type": node["type"], "label": node["label"]}
        async with self._lock(run_id), self.db.session() as s:
            row = await s.get(WorkflowRun, run_id)
            assert row is not None
            record = {**row.nodes.get(nid, {}), **changes}
            row.nodes = {**row.nodes, nid: record}
            if extra is not None:
                extra(s)
            for event_type, payload in events or []:
                if event_type.startswith("workflow.node."):
                    payload = {**base, **payload}
                await append_event(
                    s,
                    organization_id=row.organization_id,
                    event_type=event_type,
                    payload=payload,
                    run_id=run_id,
                    source_runtime=SOURCE,
                )
            await s.commit()
        return record

    # ------------------------------------------------------------------ execution
    async def _guard(self, run_id: str) -> None:
        try:
            await self._execute(run_id)
        except asyncio.CancelledError:
            raise  # cancel() records the outcome; on shutdown, recover() does
        except NodeError as exc:
            if exc.uncertain:
                await self._run_tx(run_id, [("run.paused", {"reason": "uncertain_submission"})], status="paused")
            else:
                await self._fail(run_id, exc.code, exc.message)
        except Exception:
            log.exception("workflow run crashed", extra={"run_id": run_id})
            await self._fail(run_id, "internal_error", "The workflow stopped because of an internal error.")
        finally:
            self._agents.pop(run_id, None)

    async def _fail(self, run_id: str, code: str, message: str) -> None:
        await self._close_open_work(run_id)
        error = {"code": code, "message": message}
        await self._run_tx(run_id, [("run.failed", error)], status="failed", error=error, finished_at=time.time())

    async def _finish_cancel(self, run_id: str, reason: str) -> None:
        self._cancel_requested.discard(run_id)
        await self._close_open_work(run_id)
        await self._run_tx(run_id, [("run.cancelled", {"reason": reason})], status="cancelled", finished_at=time.time())

    async def _close_open_work(self, run_id: str) -> None:
        """A run is ending: nobody can answer its approvals, and no node is still working."""
        async with self._lock(run_id), self.db.session() as s:
            row = await s.get(WorkflowRun, run_id)
            if row is not None:
                row.nodes = {
                    k: {**v, "status": "cancelled"} if v.get("status") in ("running", "waiting") else v
                    for k, v in row.nodes.items()
                }
            await s.execute(
                update(Approval)
                .where(Approval.run_id == run_id, Approval.status == "pending")
                .values(status="expired", decided_at=time.time())
            )
            await s.commit()

    async def _execute(self, run_id: str) -> None:
        assert self.checkpointer is not None, "the checkpointer is opened at startup"
        async with self.db.session() as s:
            run = await s.get(Run, run_id)
            wrun = await s.get(WorkflowRun, run_id)
        if run is None or wrun is None or run.status in TERMINAL:
            return
        org, user_id, graph_def = run.organization_id, run.created_by, wrun.graph
        agent_versions = wrun.agent_versions

        async def skip(node: dict[str, Any]) -> None:
            await self._save_node(run_id, node, status="skipped", events=[("workflow.node.skipped", {})])

        async def execute(node: dict[str, Any], values: dict[str, Any]) -> tuple[Any, str | None]:
            async with self.db.session() as s:
                row = await s.get(WorkflowRun, run_id)
                assert row is not None
                record = dict(row.nodes.get(node["id"], {}))
            if "status" not in record or record["status"] == "failed":
                record = await self._save_node(
                    run_id, node, status="running", started_at=time.time(), events=[("workflow.node.started", {})]
                )

            async def save(**kw: Any) -> None:
                record.update(await self._save_node(run_id, node, **kw))

            ctx = NodeContext(
                self.services,
                run_id=run_id,
                organization_id=org,
                user_id=user_id,
                agent_versions=agent_versions,
                node=node,
                record=record,
                save=save,
                track_agent=self._agents.setdefault(run_id, set()).add,
            )
            try:
                output, branch = await execute_node(ctx, values)
            except GraphBubbleUp:
                raise  # waiting for a person: not a failure
            except NodeError as exc:
                await save(
                    status="failed",
                    error={"code": exc.code, "message": exc.message},
                    events=[("workflow.node.failed", {"code": exc.code, "message": exc.message})],
                )
                raise
            duration = int((time.time() - float(record.get("started_at", time.time()))) * 1000)
            preview = _preview(output)
            await save(
                status="completed",
                branch=branch,
                output_preview=preview,
                duration_ms=duration,
                events=[
                    ("workflow.node.completed", {"branch": branch, "duration_ms": duration, "output_preview": preview})
                ],
            )
            return output, branch

        graph = compile_graph(graph_def, execute, skip, self.checkpointer)
        config = {"configurable": {"thread_id": run_id}, "recursion_limit": len(graph_def["nodes"]) + 10}
        snapshot = await graph.aget_state(config)
        started = bool(snapshot.values) or bool(snapshot.next)
        pending = [i for t in snapshot.tasks for i in t.interrupts]
        payload: Any = None if started else {"input": run.input, "outputs": {}, "branches": {}, "skipped": {}}
        if not started:
            await self._run_tx(run_id, [("run.started", {})], status="running", started_at=time.time())
        while True:
            if pending:
                payload = await self._wait_for_decision(run_id, pending)
            elif started and not snapshot.next:
                break  # everything had finished before a restart could record it
            await graph.ainvoke(payload, config, durability="sync")
            snapshot = await graph.aget_state(config)
            started = True
            pending = [i for t in snapshot.tasks for i in t.interrupts]
            if not pending:
                break
        await self._complete(run_id, graph_def, snapshot.values)

    async def _wait_for_decision(self, run_id: str, pending: list[Any]) -> Command[Any]:
        # the event tells open screens that the run now waits for a person
        await self._run_tx(run_id, [("checkpoint.created", {"step": len(pending)})], status="waiting_approval")
        waiting = {asyncio.create_task(self.hub.wait(i.value["approval_id"])): i for i in pending}
        try:
            done, _ = await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
            resume = {waiting[t].id: t.result().status for t in done}
        finally:
            for t in waiting:
                t.cancel()
        await self._run_tx(run_id, [], status="running")
        return Command(resume=resume)

    async def _complete(self, run_id: str, graph_def: dict[str, Any], values: dict[str, Any]) -> None:
        outputs, skipped = values.get("outputs", {}), values.get("skipped", {})
        ends = [n["id"] for n in graph_def["nodes"] if n["type"] == "end" and not skipped.get(n["id"])]
        results = [str(outputs[e]) for e in ends if e in outputs]
        if not results:
            await self._fail(run_id, "no_end_reached", "No End node was reached (for example after a rejection).")
            return
        output = "\n\n".join(results)
        steps = len(outputs)
        await self._run_tx(
            run_id,
            [("run.completed", {"output_chars": len(output), "steps": steps})],
            status="completed",
            output=output,
            finished_at=time.time(),
        )
