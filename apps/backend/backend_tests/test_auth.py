from __future__ import annotations

import pytest
from app.db.models import User
from sqlalchemy import select

from .conftest import PASSWORD, Env


async def test_first_run_creates_the_owner_once(env: Env) -> None:
    assert (await env.client.get("/api/v1/auth/status")).json() == {"needs_setup": False}
    again = await env.client.post("/api/v1/auth/setup", json={"email": "x@example.com", "password": PASSWORD})
    assert again.status_code == 409 and again.json()["detail"]["code"] == "already_set_up"


async def test_setup_validates_input() -> None:
    # Needs a fresh installation, so build one here.
    import tempfile
    from pathlib import Path

    import httpx
    from app.core.config import Settings
    from app.main import create_app

    d = Path(tempfile.mkdtemp())
    app = create_app(Settings(state_dir=d, bridge_state_dir=d), start_workers=False)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as c,
    ):
        assert (await c.get("/api/v1/auth/status")).json() == {"needs_setup": True}
        short = await c.post("/api/v1/auth/setup", json={"email": "a@example.com", "password": "short"})
        assert short.status_code == 422 and short.json()["detail"]["code"] == "weak_password"
        bad = await c.post("/api/v1/auth/setup", json={"email": "not-an-email", "password": PASSWORD})
        assert bad.status_code == 422 and bad.json()["detail"]["code"] == "invalid_email"
        assert (await c.get("/api/v1/auth/status")).json() == {"needs_setup": True}  # nothing was created


async def test_password_is_stored_as_an_argon2_hash(env: Env) -> None:
    async with env.c.db.session() as s:
        user = (await s.execute(select(User))).scalars().one()
    assert user.password_hash.startswith("$argon2id$") and PASSWORD not in user.password_hash


async def test_login_me_and_logout(env: Env) -> None:
    r = await env.client.post("/api/v1/auth/login", json={"email": "OWNER@example.com", "password": PASSWORD})
    assert r.status_code == 200
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    me = (await env.client.get("/api/v1/auth/me", headers=h)).json()
    assert me["role"] == "owner" and me["user"]["email"] == "owner@example.com" and "users:manage" in me["permissions"]
    assert (await env.client.post("/api/v1/auth/logout", headers=h)).status_code == 200
    assert (await env.client.get("/api/v1/auth/me", headers=h)).status_code == 401


async def test_wrong_password_and_throttling(env: Env) -> None:
    for _ in range(5):
        r = await env.client.post(
            "/api/v1/auth/login", json={"email": "owner@example.com", "password": "wrong-password-1"}
        )
        assert r.status_code == 401 and r.json()["detail"]["code"] == "bad_credentials"
    blocked = await env.client.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD})
    assert blocked.status_code == 429  # even the right password is refused during the lockout window


async def test_unknown_user_gets_the_same_error(env: Env) -> None:
    r = await env.client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": PASSWORD})
    assert r.status_code == 401 and r.json()["detail"]["code"] == "bad_credentials"


async def test_refresh_rotates_and_reuse_is_rejected(env: Env) -> None:
    login = (
        await env.client.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD})
    ).json()
    new = await env.client.post("/api/v1/auth/refresh", json={"refresh_token": login["refresh_token"]})
    assert new.status_code == 200 and new.json()["refresh_token"] != login["refresh_token"]
    reuse = await env.client.post("/api/v1/auth/refresh", json={"refresh_token": login["refresh_token"]})
    assert reuse.status_code == 401
    # The old access token belongs to the revoked session now.
    assert (
        await env.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {login['access_token']}"})
    ).status_code == 401
    assert (
        await env.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {new.json()['access_token']}"})
    ).status_code == 200


@pytest.mark.parametrize(
    "path", ["/agents", "/connections", "/conversations", "/runs", "/approvals", "/dashboard", "/tools", "/audit"]
)
async def test_every_data_endpoint_needs_a_token(env: Env, path: str) -> None:
    assert (await env.client.get(f"/api/v1{path}")).status_code == 401
    assert (await env.client.get(f"/api/v1{path}", headers={"Authorization": "Bearer nope"})).status_code == 401


async def test_expired_access_token_is_rejected() -> None:
    import tempfile
    from pathlib import Path

    import httpx
    from app.core.config import Settings
    from app.main import create_app

    d = Path(tempfile.mkdtemp())
    app = create_app(Settings(state_dir=d, bridge_state_dir=d, access_ttl_s=-1), start_workers=False)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as c,
    ):
        tok = (await c.post("/api/v1/auth/setup", json={"email": "a@example.com", "password": PASSWORD})).json()[
            "access_token"
        ]
        assert (await c.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"})).status_code == 401
