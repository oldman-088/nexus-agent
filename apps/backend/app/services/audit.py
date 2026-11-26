from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.core.redact import redact
from app.db.models import AuditLog


async def audit(
    session: AsyncSession,
    organization_id: str,
    action: str,
    *,
    user_id: str | None = None,
    agent_id: str | None = None,
    target_type: str = "",
    target_id: str = "",
    details: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditLog(
            id=new_id("aud"),
            organization_id=organization_id,
            actor_user_id=user_id,
            actor_agent_id=agent_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=redact(details or {}),
        )
    )
