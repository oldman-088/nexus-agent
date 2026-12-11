"""Embeddings behind one interface.

The default is a built-in **lexical** embedder: hashed words and character trigrams. It needs no model and no
network, and it only matches shared words and word parts - it does not understand meaning. A local Ollama embedding
model can be selected instead.
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from typing import Protocol

import httpx

from app.connections.loopback import NotLocal, loopback_url

DIMENSIONS = 512
_WORD = re.compile(r"\w+", re.UNICODE)
_ARABIC = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ی": "ي", "ک": "ك"})


class EmbeddingError(Exception):
    pass


class Embedder(Protocol):
    name: str

    async def embed(self, texts: list[str]) -> list[list[float]]: ...


def normalise(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(c for c in decomposed if not unicodedata.combining(c) and c != "ـ")
    return plain.translate(_ARABIC)


def _unit(vector: list[float]) -> list[float]:
    length = math.sqrt(sum(v * v for v in vector))
    return [round(v / length, 6) for v in vector] if length else vector


class LexicalEmbedder:
    name = "builtin-lexical-v1"

    def one(self, text: str) -> list[float]:
        vector = [0.0] * DIMENSIONS
        for word in _WORD.findall(normalise(text)):
            padded = f"^{word}$"
            features = [(word, 2.0)] + [(padded[i : i + 3], 0.5) for i in range(len(padded) - 2)]
            for feature, weight in features:
                digest = hashlib.blake2b(feature.encode(), digest_size=4).digest()
                vector[int.from_bytes(digest, "big") % DIMENSIONS] += weight
        return _unit(vector)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self.one(t) for t in texts]


class OllamaEmbedder:
    def __init__(self, base_url: str, model: str) -> None:
        self.base_url, self.model = base_url.rstrip("/"), model
        self.name = f"ollama:{model}"[:120]

    async def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            url = loopback_url(self.base_url)  # the memory texts stay on this machine
        except NotLocal as exc:
            raise EmbeddingError(f"The local embedding address was refused. {exc}") from exc
        try:
            async with httpx.AsyncClient(timeout=120, trust_env=False) as client:
                resp = await client.post(f"{url}/api/embed", json={"model": self.model, "input": texts})
                resp.raise_for_status()
                vectors = resp.json()["embeddings"]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise EmbeddingError("The local embedding model did not answer.") from exc
        if len(vectors) != len(texts):
            raise EmbeddingError("The local embedding model returned an unexpected answer.")
        return [_unit([float(x) for x in v]) for v in vectors]


def similarity(a: list[float], b: list[float]) -> float:
    """Cosine similarity of unit vectors."""
    return sum(x * y for x, y in zip(a, b, strict=False)) if len(a) == len(b) else 0.0
