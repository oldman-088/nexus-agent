from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.db.models import Notification
from app.events.store import append_event


async def notify(session: AsyncSession, organization_id: str, kind: str, params: dict[str, Any], link: str) -> None:
    """Stored in the caller's transaction; the event makes open screens refresh."""
    session.add(Notification(id=new_id("ntf"), organization_id=organization_id, kind=kind, params=params, link=link))
    await append_event(
        session,
        organization_id=organization_id,
        event_type="notification.created",
        payload={"kind": kind},
        source_runtime="platform",
    )
