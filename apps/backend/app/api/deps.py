from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import AuthContext
from app.services import auth as auth_service
from app.services.errors import AppError


def container(request: Request):  # type: ignore[no-untyped-def]
    return request.app.state.c


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.c.db.session() as session:
        yield session


async def get_ctx(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> AuthContext:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError("unauthenticated", "Sign in first.", 401)
    return await auth_service.authenticate(session, authorization[7:].strip())


Session = Annotated[AsyncSession, Depends(get_session)]
Ctx = Annotated[AuthContext, Depends(get_ctx)]
