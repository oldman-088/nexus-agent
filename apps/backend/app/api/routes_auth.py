from __future__ import annotations

import time

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.db.models import Organization, User
from app.services import auth as auth_service
from app.services.errors import AppError

from .deps import Ctx, Session

router = APIRouter(prefix="/auth", tags=["auth"])

MAX_FAILURES, WINDOW_S = 5, 300


class SetupBody(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)
    display_name: str = Field(default="", max_length=120)
    organization_name: str = Field(default="", max_length=120)


class LoginBody(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class RefreshBody(BaseModel):
    refresh_token: str = Field(max_length=200)


def _tokens(t: auth_service.TokenPair) -> dict[str, object]:
    return {
        "access_token": t.access_token,
        "refresh_token": t.refresh_token,
        "expires_in": t.expires_in,
        "token_type": "bearer",
    }


@router.get("/status")
async def status(session: Session) -> dict[str, bool]:
    return {"needs_setup": await auth_service.needs_setup(session)}


@router.post("/setup")
async def setup(body: SetupBody, request: Request, session: Session) -> dict[str, object]:
    c = request.app.state.c
    user = await auth_service.create_owner(
        session,
        email=body.email,
        password=body.password,
        display_name=body.display_name,
        org_name=body.organization_name,
    )
    pair = await auth_service.login(session, c.settings, user.email, body.password)
    await session.commit()
    return _tokens(pair)


@router.post("/login")
async def login(body: LoginBody, request: Request, session: Session) -> dict[str, object]:
    failures = request.app.state.c.login_failures
    key = body.email.strip().lower()
    now = time.time()
    recent = [t for t in failures[key] if now - t < WINDOW_S]
    if len(recent) >= MAX_FAILURES:
        raise AppError("too_many_attempts", "Too many failed sign-ins. Wait a few minutes and try again.", 429)
    try:
        pair = await auth_service.login(session, request.app.state.c.settings, body.email, body.password)
    except AppError:
        failures[key].append(now)
        raise
    failures.pop(key, None)
    await session.commit()
    return _tokens(pair)


@router.post("/refresh")
async def refresh(body: RefreshBody, request: Request, session: Session) -> dict[str, object]:
    try:
        pair = await auth_service.refresh(session, request.app.state.c.settings, body.refresh_token)
    except AppError:
        await session.commit()  # persists the revocation of a reused token
        raise
    await session.commit()
    return _tokens(pair)


@router.post("/logout")
async def logout(ctx: Ctx, session: Session) -> dict[str, bool]:
    await auth_service.logout(session, ctx)
    await session.commit()
    return {"ok": True}


@router.get("/me")
async def me(ctx: Ctx, session: Session) -> dict[str, object]:
    user = await session.get(User, ctx.user_id)
    org = await session.get(Organization, ctx.organization_id)
    assert user is not None and org is not None
    return {
        "user": {"id": user.id, "email": user.email, "display_name": user.display_name},
        "organization": {"id": org.id, "name": org.name, "settings": org.settings or {}},
        "role": ctx.role,
        "permissions": sorted(ctx.permissions),
    }
