from __future__ import annotations

import asyncio
import shutil
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.connections.base import ConnectionFailure, ModelConnection
from app.core.config import Settings
from app.core.ids import new_id
from app.core.security import hash_password
from app.db.models import Organization, OrganizationMember, User
from app.main import Container, create_app
from sqlalchemy import select

from .fakes import ScriptedConnection

PASSWORD = "correct horse battery"


@dataclass
class Env:
    app: Any
    c: Container
    client: httpx.AsyncClient
    token: str
    headers: dict[str, str]
    state_dir: Path

    async def api(self, method: str, path: str, *, headers: dict[str, str] | None = None, **kw: Any) -> httpx.Response:
        return await self.client.request(method, f"/api/v1{path}", headers=headers or self.headers, **kw)

    def use(self, conn: ModelConnection) -> None:
        """Make every run use this fake connection."""

        async def resolve(_s: Any, _run: Any, _hint: Any) -> ModelConnection:
            return conn

        self.c.runtime.deps.resolve_connection = resolve

    async def wait_run(self, run_id: str, *statuses: str, wait_s: float = 15.0) -> dict[str, Any]:
        want = set(statuses or ("completed", "failed", "cancelled", "paused"))
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline:
            run = (await self.api("GET", f"/runs/{run_id}")).json()["run"]
            if run["status"] in want:
                return run  # type: ignore[no-any-return]
            await asyncio.sleep(0.05)
        raise AssertionError(f"run {run_id} did not reach {want}; last status {run['status']}")

    async def make_agent(self, **spec: Any) -> dict[str, Any]:
        body = {"name": "Helper", "role": "assistant", "goal": "help", "instructions": "Be brief.", "tools": [], **spec}
        r = await self.api("POST", "/agents", json=body)
        assert r.status_code == 201, r.text
        return r.json()  # type: ignore[no-any-return]

    async def chat(self, agent_id: str, text: str) -> tuple[str, str]:
        conv = (await self.api("POST", "/conversations", json={"agent_id": agent_id})).json()
        r = await self.api("POST", f"/conversations/{conv['id']}/messages", json={"text": text})
        assert r.status_code == 202, r.text
        return conv["id"], r.json()["run"]["id"]  # type: ignore[no-any-return]

    async def events(self, run_id: str) -> list[dict[str, Any]]:
        return (await self.api("GET", f"/runs/{run_id}/events")).json()["events"]  # type: ignore[no-any-return]


@pytest.fixture(scope="session")
def template_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A fully migrated empty SQLite database, copied for every test (migrating once keeps the suite fast)."""
    from app.db.migrate import _upgrade

    path = tmp_path_factory.mktemp("template") / "nexus.db"
    _upgrade(f"sqlite+aiosqlite:///{path}")
    return path


def fresh_state(tmp_path: Path, template: Path, name: str = "state") -> Settings:
    state = tmp_path / name
    state.mkdir(parents=True, exist_ok=True)
    shutil.copy(template, state / "nexus.db")
    return Settings(state_dir=state, bridge_state_dir=tmp_path / "bridge", worker_heartbeat_s=0.2)


@pytest.fixture
async def env(tmp_path: Path, template_db: Path) -> AsyncIterator[Env]:
    settings = fresh_state(tmp_path, template_db)
    app = create_app(settings, migrate=False)
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client,
    ):
        r = await client.post(
            "/api/v1/auth/setup",
            json={
                "email": "owner@example.com",
                "password": PASSWORD,
                "display_name": "Owner",
                "organization_name": "Org A",
            },
        )
        assert r.status_code == 200, r.text
        token = r.json()["access_token"]
        yield Env(app, app.state.c, client, token, {"Authorization": f"Bearer {token}"}, settings.state_dir)


async def add_user(
    env: Env, *, email: str, role: str, org_id: str | None = None, org_name: str | None = None
) -> dict[str, str]:
    """Insert a user directly (there is no invite flow yet) and sign in. Returns auth headers."""
    async with env.c.db.session() as s:
        if org_id is None:
            org = Organization(id=new_id("org"), name=org_name or "Org B", slug=new_id("org")[4:14])
            s.add(org)
            await s.flush()
            org_id = org.id
        user = User(id=new_id("user"), email=email, password_hash=hash_password(PASSWORD), display_name=email)
        s.add(user)
        await s.flush()
        s.add(OrganizationMember(id=new_id("mem"), organization_id=org_id, user_id=user.id, role=role))
        await s.commit()
    r = await env.client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def owner_org_id(env: Env) -> str:
    async with env.c.db.session() as s:
        return (await s.execute(select(Organization.id).where(Organization.name == "Org A"))).scalar_one()


__all__ = ["Callable", "ConnectionFailure", "Env", "ScriptedConnection"]


# ------------------------------------------------------------------------------- hang diagnostics (opt-in)
def _install_hang_dump() -> None:
    """``NEXUS_TEST_HANG_DUMP=<seconds> pytest ...`` prints every pending asyncio task with its stack, and the
    threads, once after that many seconds, into ``NEXUS_TEST_HANG_FILE`` (pytest captures stderr, and a killed run loses
    what was captured). Finds where an intermittent hang sits; inert unless the variable is set."""
    import asyncio.base_events as be
    import faulthandler
    import os
    import tempfile
    import threading
    import time

    delay = float(os.environ.get("NEXUS_TEST_HANG_DUMP", "0") or 0)
    if delay <= 0:
        return
    loops: list[asyncio.AbstractEventLoop] = []
    original = be.BaseEventLoop.run_until_complete

    def tracked(self: asyncio.BaseEventLoop, future: Any) -> Any:
        if self not in loops:
            loops.append(self)
        return original(self, future)

    be.BaseEventLoop.run_until_complete = tracked  # type: ignore[method-assign]

    def dump() -> None:
        time.sleep(delay)
        path = os.environ.get("NEXUS_TEST_HANG_FILE") or f"{tempfile.gettempdir()}/nexus-hang-{os.getpid()}.txt"
        out = open(path, "w", buffering=1)  # noqa: SIM115 - stays open for the callbacks on the loops
        faulthandler.dump_traceback(file=out, all_threads=True)
        for loop in loops:
            if loop.is_closed():
                continue

            def show(loop: asyncio.AbstractEventLoop = loop) -> None:
                for task in asyncio.all_tasks(loop):
                    if not task.done():
                        print(f"PENDING {task.get_name()} cancelling={task.cancelling()}", file=out)
                        task.print_stack(limit=8, file=out)

            loop.call_soon_threadsafe(show)

    threading.Thread(target=dump, daemon=True, name="hang-dump").start()


_install_hang_dump()
