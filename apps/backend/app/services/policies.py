"""Configurable approval policies, stored per organization (``Organization.settings["approval_policies"]``).

Every approval point in NEXUS belongs to one category, and each category has one of three policies:

* ``auto``     approved by policy (an approval record is still written, so history and audit stay whole)
* ``human``    the owner decides (today's behaviour, and the default for everything sensitive)
* ``disabled`` the operation never runs

Safety rules that the settings cannot change:
* the default of every category is ``human``; nothing becomes automatic unless the owner turns it on;
* ``auto`` is only offered where the operation is routine. Medium or high risk tools can be ``human`` or
  ``disabled``, never ``auto``;
* a review the reviewer could not give (an unreadable verdict) always goes to the owner.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import AuthContext, require
from app.db.models import Organization

from .audit import audit
from .errors import AppError

AUTO, HUMAN, DISABLED = "auto", "human", "disabled"

# category -> the policies it may take. The first one is not special; DEFAULT below is.
ALLOWED: dict[str, tuple[str, ...]] = {
    "plan": (AUTO, HUMAN, DISABLED),  # approving a mission's plan before work starts
    "merge_main": (AUTO, HUMAN, DISABLED),  # merging an approved pull request into the protected main branch
    "tools_low_risk": (AUTO, HUMAN, DISABLED),  # a low-risk tool the agent is configured to ask about
    "tools_high_risk": (HUMAN, DISABLED),  # medium/high-risk tools (shell, MCP...): never automatic
}
DEFAULT: dict[str, str] = {k: HUMAN for k in ALLOWED}


def clean(raw: Any) -> dict[str, str]:
    """The stored policies, with unknown or invalid values replaced by the safe default."""
    out = dict(DEFAULT)
    if isinstance(raw, dict):
        for key, value in raw.items():
            if key in ALLOWED and value in ALLOWED[key]:
                out[key] = str(value)
    return out


def tool_category(risk: str) -> str:
    return "tools_low_risk" if risk == "low" else "tools_high_risk"


async def get_policies(session: AsyncSession, organization_id: str) -> dict[str, str]:
    org = await session.get(Organization, organization_id)
    return clean(((org.settings or {}) if org else {}).get("approval_policies"))


async def policy_of(session: AsyncSession, organization_id: str, category: str) -> str:
    return (await get_policies(session, organization_id))[category]


async def set_policies(session: AsyncSession, ctx: AuthContext, changes: dict[str, str]) -> dict[str, str]:
    """Change some policies. Owners and admins only; every change is audited with the old and the new value."""
    require(ctx, "settings:write")
    for key, value in changes.items():
        if key not in ALLOWED:
            raise AppError("unknown_policy", f"Unknown approval category: {key}", 422)
        if value not in ALLOWED[key]:
            raise AppError(
                "policy_not_allowed",
                f"{key} cannot be {value!r}; allowed: {', '.join(ALLOWED[key])}.",
                422,
            )
    org = await session.get(Organization, ctx.organization_id)
    assert org is not None
    before = clean((org.settings or {}).get("approval_policies"))
    after = {**before, **changes}
    org.settings = {**(org.settings or {}), "approval_policies": after}
    for key in changes:
        if before[key] != after[key]:
            await audit(
                session,
                ctx.organization_id,
                "approval_policy.update",
                user_id=ctx.user_id,
                details={"category": key, "from": before[key], "to": after[key]},
            )
    await session.commit()
    return after
