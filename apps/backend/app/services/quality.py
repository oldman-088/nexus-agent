"""The owner's quality settings for the whole project (the organization). Only the owner or an admin changes them;
no mission, worker or reviewer can.

``required_checks``: every change of every mission must pass them, however the mission was started. A mission may
add its own; it cannot take one of these away.
``check_merge_result``: when main has moved since a branch was made, run the checks again on what the merge would
produce.
``fake_secrets``: SHA-256 of exact values that look like credentials but are test data. See docs/QUALITY_SETTINGS.md."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import AuthContext, require
from app.db.models import Organization
from app.workforce import verify

from .audit import audit
from .errors import AppError

KEY = "quality"
MAX_FAKES = 200
_SHA256 = re.compile(r"[0-9a-f]{64}")


class Quality(BaseModel):
    model_config = ConfigDict(extra="forbid")
    required_checks: list[str] = Field(default_factory=list, max_length=verify.MAX_COMMANDS)
    check_merge_result: bool = False
    fake_secrets: list[str] = Field(default_factory=list, max_length=MAX_FAKES)


async def get_quality(session: AsyncSession, organization_id: str) -> Quality:
    org = await session.get(Organization, organization_id)
    raw: Any = ((org.settings or {}) if org else {}).get(KEY) or {}
    return Quality.model_validate(raw)


async def set_quality(session: AsyncSession, ctx: AuthContext, body: Quality) -> Quality:
    require(ctx, "settings:write")
    checks = [c.strip() for c in body.required_checks if c.strip()]
    refused = verify.parse_commands(checks)[1]
    if refused:
        raise AppError("invalid_check", f"A required check may not run: {refused[0].reason}", 422)
    fakes = sorted({f.strip().lower() for f in body.fake_secrets if f.strip()})
    if not all(_SHA256.fullmatch(f) for f in fakes):
        raise AppError("invalid_fingerprint", "A test value is named by its SHA-256 (64 hex characters).", 422)
    after = Quality(required_checks=checks, check_merge_result=body.check_merge_result, fake_secrets=fakes)
    org = await session.get(Organization, ctx.organization_id)
    assert org is not None
    before = await get_quality(session, ctx.organization_id)
    org.settings = {**(org.settings or {}), KEY: after.model_dump()}
    if before != after:
        await audit(
            session,
            ctx.organization_id,
            "quality_settings.update",
            user_id=ctx.user_id,
            details={"from": before.model_dump(), "to": after.model_dump()},
        )
    await session.commit()
    return after
