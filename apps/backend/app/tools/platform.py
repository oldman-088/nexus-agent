"""Tools backed by the platform's own data: memory and knowledge. Scopes come from the run, never from the model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from app.core.redact import redact_text
from app.db.base import Database
from app.db.models import TeamMember
from app.knowledge import service as knowledge
from app.memory import service as memory
from app.memory.embeddings import EmbeddingError


class PlatformError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


@dataclass(frozen=True)
class PlatformContext:
    """Who is calling. ``knowledge_bases`` is what the owner granted to this agent or node."""

    db: Database
    organization_id: str
    agent_id: str | None = None
    conversation_id: str | None = None
    user_id: str | None = None

    async def readable(self) -> list[memory.Scope]:
        scopes: list[memory.Scope] = [("organization", self.organization_id)]
        if self.user_id:
            scopes.append(("user", self.user_id))
        if self.conversation_id:
            scopes.append(("conversation", self.conversation_id))
        if self.agent_id:
            scopes.append(("agent", self.agent_id))
            async with self.db.session() as s:
                teams = await s.execute(select(TeamMember.team_id).where(TeamMember.agent_id == self.agent_id))
                scopes += [("team", t) for t in teams.scalars()]
        return scopes

    async def writable(self, scope: str) -> str:
        """The scope id a tool may write to. Organization memory is the owner's to write."""
        target = {"agent": self.agent_id, "conversation": self.conversation_id, "user": self.user_id}.get(scope)
        if not target:
            raise PlatformError("not_allowed", f"This run cannot write {scope} memory.")
        return target

    async def save(self, scope: str, content: str, scope_id: str | None = None) -> dict[str, Any]:
        target = scope_id or await self.writable(scope)
        if redact_text(content) != content:  # what an agent remembers comes back in later prompts
            raise PlatformError("secret_refused", "This looks like it holds a secret; secrets are never remembered.")
        try:
            async with self.db.session() as s:
                row = await memory.add(s, self.organization_id, scope, target, content, "agent")
                await s.commit()
        except EmbeddingError as exc:
            raise PlatformError("embedding_failed", str(exc)) from exc
        return {"saved": True, "id": row.id, "scope": scope}

    async def recall(self, query: str, scopes: list[memory.Scope] | None = None) -> dict[str, Any]:
        try:
            async with self.db.session() as s:
                found = await memory.search(s, self.organization_id, scopes or await self.readable(), query)
        except EmbeddingError as exc:
            raise PlatformError("embedding_failed", str(exc)) from exc
        return {
            "results": [{"id": m.id, "scope": m.scope, "content": m.content, "score": round(x, 3)} for x, m in found]
        }

    async def retrieve(self, bases: list[str], query: str) -> dict[str, Any]:
        if not bases:
            return {
                "configured": False,
                "query": query,
                "results": [],
                "message": "Knowledge search is not configured.",
            }
        try:
            async with self.db.session() as s:
                results = await knowledge.search(s, self.organization_id, bases, query)
        except EmbeddingError as exc:
            raise PlatformError("embedding_failed", str(exc)) from exc
        return {"configured": True, "query": query, "results": results}
