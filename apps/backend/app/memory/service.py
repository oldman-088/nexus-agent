"""Scoped memory. Every read and write names its scopes; nothing is ever searched across scopes by default."""

from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Any

from sqlalchemy import and_, delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.db.models import Memory, Organization, ProviderConnection

from .embeddings import Embedder, LexicalEmbedder, OllamaEmbedder, similarity

SCOPES = ("conversation", "agent", "team", "user", "organization")
SEARCH_LIMIT = 5000
MIN_SCORE = 0.05
Scope = tuple[str, str]  # (scope, scope id)


async def embedder_for(session: AsyncSession, organization_id: str) -> Embedder:
    org = await session.get(Organization, organization_id)
    choice = ((org.settings or {}) if org else {}).get("embeddings") or {}
    if choice.get("connection_id"):
        row = await session.get(ProviderConnection, choice["connection_id"])
        if row is not None and row.organization_id == organization_id and row.kind == "local" and row.enabled:
            url = str((row.config or {}).get("base_url") or "http://127.0.0.1:11434")
            return OllamaEmbedder(url, str(choice.get("model") or ""))
    return LexicalEmbedder()


def _within(organization_id: str, scopes: Sequence[Scope]) -> Any:
    return and_(
        Memory.organization_id == organization_id,
        or_(*(and_(Memory.scope == s, Memory.scope_id == i) for s, i in scopes)),
        or_(Memory.expires_at.is_(None), Memory.expires_at > time.time()),
    )


async def retention_days(session: AsyncSession, organization_id: str) -> dict[str, int]:
    org = await session.get(Organization, organization_id)
    return dict(((org.settings or {}) if org else {}).get("memory_retention_days") or {})


async def add(
    session: AsyncSession, organization_id: str, scope: str, scope_id: str, content: str, source: str
) -> Memory:
    embedder = await embedder_for(session, organization_id)
    vector = (await embedder.embed([content]))[0]
    days = (await retention_days(session, organization_id)).get(scope)
    now = time.time()
    row = Memory(
        id=new_id("memo"),
        organization_id=organization_id,
        scope=scope,
        scope_id=scope_id,
        content=content,
        embedding=vector,
        embedder=embedder.name,
        source=source,
        created_at=now,
        updated_at=now,
        expires_at=now + days * 86400 if days else None,
    )
    session.add(row)
    await session.flush()
    return row


async def search(
    session: AsyncSession, organization_id: str, scopes: Sequence[Scope], query: str, limit: int = 5
) -> list[tuple[float, Memory]]:
    if not scopes:
        return []
    embedder = await embedder_for(session, organization_id)
    vector = (await embedder.embed([query]))[0]
    rows = (
        await session.execute(
            select(Memory)
            .where(_within(organization_id, scopes), Memory.embedder == embedder.name)
            .order_by(Memory.updated_at.desc())
            .limit(SEARCH_LIMIT)
        )
    ).scalars()
    scored = [(similarity(vector, m.embedding), m) for m in rows]
    return sorted((x for x in scored if x[0] >= MIN_SCORE), key=lambda x: -x[0])[:limit]


async def sweep(session: AsyncSession) -> int:
    """Delete what has expired, and what is older than its organization's current retention policy."""
    result = await session.execute(delete(Memory).where(Memory.expires_at <= time.time()))
    removed = int(result.rowcount or 0)  # type: ignore[attr-defined]
    for org in (await session.execute(select(Organization))).scalars():
        for scope, days in ((org.settings or {}).get("memory_retention_days") or {}).items():
            if days:
                result = await session.execute(
                    delete(Memory).where(
                        Memory.organization_id == org.id,
                        Memory.scope == scope,
                        Memory.created_at < time.time() - days * 86400,
                    )
                )
                removed += int(result.rowcount or 0)  # type: ignore[attr-defined]
    return removed
