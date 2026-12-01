"""Software-team runtime (spec 4.5): the AgentRuntime face of the workforce engine (a mission is a run)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.db.base import Database
from app.db.models import Mission, Run
from app.runtimes.base import RunHandle, RunSpec, RunState, RuntimeCapabilities, UnsupportedOperation

from .engine import WorkforceEngine


class SoftwareTeamRuntime:
    name = "software_team"

    def __init__(self, engine: WorkforceEngine, db: Database) -> None:
        self.engine, self.db = engine, db

    async def _mission_id(self, run_id: str) -> str:
        async with self.db.session() as s:
            mid = (await s.execute(select(Mission.id).where(Mission.run_id == run_id))).scalar_one_or_none()
        if mid is None:
            raise LookupError(run_id)
        return str(mid)

    async def capabilities(self) -> RuntimeCapabilities:
        return RuntimeCapabilities(
            cancel=True, pause=True, resume=True, native_tools=False, text_action_protocol=False, checkpoints=True
        )

    async def start(self, run: RunSpec) -> RunHandle:
        mid = await self._mission_id(run.run_id)
        self.engine.kick(mid)
        task = self.engine._tasks[mid]
        return RunHandle(run.run_id, task)

    async def cancel(self, run_id: str) -> None:
        await self.engine.cancel(await self._mission_id(run_id))

    async def pause(self, run_id: str) -> None:
        raise UnsupportedOperation("pause: use the mission's pause action")

    async def resume(self, run_id: str, input: dict[str, Any] | None = None) -> None:
        self.engine.kick(await self._mission_id(run_id))

    async def get_state(self, run_id: str) -> RunState:
        async with self.db.session() as s:
            run = await s.get(Run, run_id)
            if run is None:
                raise LookupError(run_id)
            return RunState(run_id=run.id, status=run.status, step=0, pending=None, last_sequence=run.last_sequence)  # type: ignore[arg-type]
