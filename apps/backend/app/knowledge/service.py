"""Knowledge bases: plain-text documents, chunked, embedded, retrieved with their source."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.db.models import Chunk, Document, KnowledgeBase
from app.memory.embeddings import similarity
from app.memory.service import embedder_for

CHUNK_CHARS = 900
OVERLAP = 150
MAX_DOCUMENT_CHARS = 500_000
SEARCH_LIMIT = 20_000
MIN_SCORE = 0.05
BATCH = 32


def chunk(text: str) -> list[str]:
    """Split on paragraph, line, sentence or word boundaries, with a little overlap."""
    text = text.replace("\r\n", "\n").strip()
    out: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + CHUNK_CHARS)
        if end < len(text):
            window = text[start:end]
            for mark in ("\n\n", "\n", ". ", " "):
                cut = window.rfind(mark)
                if cut > CHUNK_CHARS // 2:
                    end = start + cut + len(mark)
                    break
        piece = text[start:end].strip()
        if piece:
            out.append(piece)
        if end >= len(text):
            break
        start = max(end - OVERLAP, start + 1)
    return out


async def add_document(session: AsyncSession, base: KnowledgeBase, name: str, text: str) -> Document:
    pieces = chunk(text)
    embedder = await embedder_for(session, base.organization_id)
    vectors: list[list[float]] = []
    for i in range(0, len(pieces), BATCH):
        vectors += await embedder.embed(pieces[i : i + BATCH])
    document = Document(
        id=new_id("doc"),
        organization_id=base.organization_id,
        knowledge_base_id=base.id,
        name=name[:200],
        chars=len(text),
        chunk_count=len(pieces),
    )
    session.add(document)
    await session.flush()
    for position, (piece, vector) in enumerate(zip(pieces, vectors, strict=True)):
        session.add(
            Chunk(
                id=new_id("chk"),
                organization_id=base.organization_id,
                knowledge_base_id=base.id,
                document_id=document.id,
                position=position,
                content=piece,
                embedding=vector,
                embedder=embedder.name,
            )
        )
    return document


async def search(
    session: AsyncSession, organization_id: str, base_ids: list[str], query: str, limit: int = 5
) -> list[dict[str, Any]]:
    if not base_ids:
        return []
    embedder = await embedder_for(session, organization_id)
    vector = (await embedder.embed([query]))[0]
    rows = await session.execute(
        select(Chunk, Document.name)
        .join(Document, Document.id == Chunk.document_id)
        .where(
            Chunk.organization_id == organization_id,
            Chunk.knowledge_base_id.in_(base_ids),
            Chunk.embedder == embedder.name,
        )
        .limit(SEARCH_LIMIT)
    )
    scored = [(similarity(vector, c.embedding), c, name) for c, name in rows.all()]
    best = sorted((x for x in scored if x[0] >= MIN_SCORE), key=lambda x: -x[0])[:limit]
    return [
        {
            "source": {"document_id": c.document_id, "document": name, "chunk": c.position + 1},
            "knowledge_base_id": c.knowledge_base_id,
            "score": round(score, 3),
            "text": c.content,
        }
        for score, c, name in best
    ]
