"""Local owner account, sessions with refresh, organization membership."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.ids import new_id
from app.core.rbac import PERMISSIONS, ROLE_PERMISSIONS, ROLES, AuthContext
from app.core.security import MIN_PASSWORD_LENGTH, hash_password, hash_token, needs_rehash, new_token, verify_password
from app.db.models import (
    Organization,
    OrganizationMember,
    Permission,
    Role,
    RolePermission,
    User,
    UserSession,
)
from app.services.errors import AppError


class AuthError(AppError):
    def __init__(self, code: str, message: str, status: int = 401) -> None:
        super().__init__(code, message, status)


@dataclass
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int


_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}$")


async def seed_rbac(session: AsyncSession) -> None:
    """Idempotently store the role/permission catalogue in the database."""
    have_roles = set((await session.execute(select(Role.name))).scalars())
    for role in ROLES:
        if role not in have_roles:
            session.add(Role(name=role, description=f"{role} role"))
    have_perms = set((await session.execute(select(Permission.code))).scalars())
    for code in PERMISSIONS:
        if code not in have_perms:
            session.add(Permission(code=code))
    await session.flush()
    have_pairs = set((await session.execute(select(RolePermission.role, RolePermission.permission))).all())
    for role, perms in ROLE_PERMISSIONS.items():
        for perm in perms:
            if (role, perm) not in have_pairs:
                session.add(RolePermission(role=role, permission=perm))
    await session.flush()


async def needs_setup(session: AsyncSession) -> bool:
    return (await session.execute(select(func.count()).select_from(User))).scalar_one() == 0


async def create_owner(session: AsyncSession, *, email: str, password: str, display_name: str, org_name: str) -> User:
    """First run only. Creates the owner, their organization and the membership."""
    if not await needs_setup(session):
        raise AuthError("already_set_up", "This installation already has an owner.", 409)
    email = email.strip().lower()
    if not _EMAIL.match(email):
        raise AuthError("invalid_email", "Enter a valid email address.", 422)
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AuthError("weak_password", f"The password must be at least {MIN_PASSWORD_LENGTH} characters.", 422)
    await seed_rbac(session)
    user = User(
        id=new_id("user"),
        email=email,
        password_hash=hash_password(password),
        display_name=display_name.strip() or email,
    )
    org = Organization(id=new_id("org"), name=org_name.strip() or "My workspace", slug=new_id("org")[4:14])
    session.add_all([user, org])
    await session.flush()
    session.add(OrganizationMember(id=new_id("mem"), organization_id=org.id, user_id=user.id, role="owner"))
    await session.flush()
    return user


async def _membership(session: AsyncSession, user_id: str) -> OrganizationMember | None:
    stmt = (
        select(OrganizationMember).where(OrganizationMember.user_id == user_id).order_by(OrganizationMember.created_at)
    )
    return (await session.execute(stmt)).scalars().first()


async def _issue(session: AsyncSession, settings: Settings, user_id: str, organization_id: str) -> TokenPair:
    access, refresh = new_token(), new_token()
    now = time.time()
    session.add(
        UserSession(
            id=new_id("ses"),
            user_id=user_id,
            organization_id=organization_id,
            access_hash=hash_token(access),
            refresh_hash=hash_token(refresh),
            access_expires_at=now + settings.access_ttl_s,
            refresh_expires_at=now + settings.refresh_ttl_s,
        )
    )
    await session.flush()
    return TokenPair(access, refresh, settings.access_ttl_s)


async def login(session: AsyncSession, settings: Settings, email: str, password: str) -> TokenPair:
    user = (await session.execute(select(User).where(User.email == email.strip().lower()))).scalar_one_or_none()
    # Same error and similar work for unknown user and wrong password.
    if user is None:
        verify_password(hash_password("x" * MIN_PASSWORD_LENGTH), password)
        raise AuthError("bad_credentials", "Email or password is not correct.")
    if not user.is_active or not verify_password(user.password_hash, password):
        raise AuthError("bad_credentials", "Email or password is not correct.")
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    member = await _membership(session, user.id)
    if member is None:
        raise AuthError("no_organization", "This account has no organization.", 403)
    return await _issue(session, settings, user.id, member.organization_id)


async def refresh(session: AsyncSession, settings: Settings, refresh_token: str) -> TokenPair:
    h = hash_token(refresh_token)
    row = (await session.execute(select(UserSession).where(UserSession.refresh_hash == h))).scalar_one_or_none()
    if row is None or row.revoked or row.refresh_expires_at < time.time():
        if row is not None:
            row.revoked = True  # a reused or expired refresh token ends that session
        raise AuthError("invalid_refresh", "Sign in again.")
    row.revoked = True  # rotation: the old refresh token cannot be used twice
    return await _issue(session, settings, row.user_id, row.organization_id)


async def logout(session: AsyncSession, ctx: AuthContext) -> None:
    row = await session.get(UserSession, ctx.session_id)
    if row is not None:
        row.revoked = True


async def authenticate(session: AsyncSession, access_token: str) -> AuthContext:
    row = (
        await session.execute(select(UserSession).where(UserSession.access_hash == hash_token(access_token)))
    ).scalar_one_or_none()
    if row is None or row.revoked or row.access_expires_at < time.time():
        raise AuthError("invalid_token", "Sign in again.")
    member = (
        await session.execute(
            select(OrganizationMember).where(
                OrganizationMember.user_id == row.user_id, OrganizationMember.organization_id == row.organization_id
            )
        )
    ).scalar_one_or_none()
    if member is None:
        raise AuthError("no_organization", "Access to this organization was removed.", 403)
    return AuthContext(user_id=row.user_id, organization_id=row.organization_id, role=member.role, session_id=row.id)
