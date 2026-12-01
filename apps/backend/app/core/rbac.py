"""Roles and permissions. Checks live in the service layer (``require``), never only in the UI."""

from __future__ import annotations

from dataclasses import dataclass

ROLES = ("owner", "admin", "member", "viewer")

PERMISSIONS = (
    "agents:read",
    "agents:write",
    "connections:read",
    "connections:write",
    "chat:use",
    "runs:read",
    "runs:cancel",
    "approvals:decide",
    "audit:read",
    "settings:write",
    "users:manage",
    "missions:read",
    "missions:write",
    "system:emergency_stop",
    "workflows:read",
    "workflows:write",
)

_VIEWER = {"agents:read", "connections:read", "runs:read", "missions:read", "workflows:read"}
_MEMBER = _VIEWER | {"agents:write", "chat:use", "runs:cancel", "approvals:decide", "missions:write", "workflows:write"}
_ADMIN = _MEMBER | {"connections:write", "audit:read", "settings:write", "system:emergency_stop"}
ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "viewer": frozenset(_VIEWER),
    "member": frozenset(_MEMBER),
    "admin": frozenset(_ADMIN),
    "owner": frozenset(PERMISSIONS),
}


class Forbidden(Exception):
    def __init__(self, permission: str) -> None:
        super().__init__(permission)
        self.permission = permission


@dataclass(frozen=True)
class AuthContext:
    user_id: str
    organization_id: str
    role: str
    session_id: str

    @property
    def permissions(self) -> frozenset[str]:
        return ROLE_PERMISSIONS.get(self.role, frozenset())

    def can(self, permission: str) -> bool:
        return permission in self.permissions


def require(ctx: AuthContext, permission: str) -> None:
    if not ctx.can(permission):
        raise Forbidden(permission)
