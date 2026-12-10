"""Document ingestion and retrieval on pgvector, using the gateway's own models.

Embeddings and reranking go through the gateway, so a RAG application is metered
and access-controlled like any other tenant.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

logger = logging.getLogger(__name__)

EMBEDDING_DIMENSIONS = 1024  # Qwen3-Embedding-0.6B
_BATCH = 16


class RagError(RuntimeError):
    """Ingestion or retrieval could not be completed."""


@dataclass(frozen=True)
class Chunk:
    source: str
    position: int
    text: str


class Embedder(Protocol):
    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class Reranker(Protocol):
    def rerank(self, query: str, passages: Sequence[str]) -> list[int]:
        """Indexes of ``passages``, best first."""
        ...


class Store(Protocol):
    def replace(
        self, source: str, chunks: Sequence[Chunk], vectors: Sequence[list[float]]
    ) -> None: ...

    def search(self, vector: list[float], limit: int) -> list[Chunk]: ...


def split(source: str, text: str, max_chars: int = 1200) -> list[Chunk]:
    """Pack whole paragraphs into chunks; only an oversized paragraph is cut."""
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    pieces: list[str] = []
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = paragraph.strip()
        pieces.extend(paragraph[i : i + max_chars] for i in range(0, len(paragraph), max_chars))
    packed: list[str] = []
    for piece in pieces:
        if packed and len(packed[-1]) + len(piece) + 2 <= max_chars:
            packed[-1] = f"{packed[-1]}\n\n{piece}"
        else:
            packed.append(piece)
    return [Chunk(source, position, body) for position, body in enumerate(packed)]


def ingest(paths: Iterable[Path], root: Path, embedder: Embedder, store: Store) -> int:
    """(Re)index the given files; returns the number of chunks stored.

    Each file replaces its earlier chunks, so running this again is safe.
    """
    total = 0
    for path in paths:
        source = path.relative_to(root).as_posix()
        chunks = split(source, path.read_text(encoding="utf-8"))
        vectors: list[list[float]] = []
        for start in range(0, len(chunks), _BATCH):
            vectors += embedder.embed([c.text for c in chunks[start : start + _BATCH]])
        if len(vectors) != len(chunks):
            raise RagError(f"{source}: got {len(vectors)} vectors for {len(chunks)} chunks")
        store.replace(source, chunks, vectors)
        total += len(chunks)
        logger.info("indexed %s (%d chunks)", source, len(chunks))
    return total


def retrieve(
    question: str,
    embedder: Embedder,
    reranker: Reranker,
    store: Store,
    candidates: int = 12,
    keep: int = 3,
) -> list[Chunk]:
    """Nearest chunks by vector distance, reordered by the reranker."""
    (vector,) = embedder.embed([question])
    found = store.search(vector, candidates)
    if not found:
        return []
    order = reranker.rerank(question, [c.text for c in found])
    return [found[i] for i in order[:keep]]


_SCHEMA = f"""
create table if not exists chunks (
  source text not null,
  position int not null,
  body text not null,
  embedding vector({EMBEDDING_DIMENSIONS}) not null,
  primary key (source, position)
);
create index if not exists chunks_embedding on chunks using hnsw (embedding vector_cosine_ops);
"""


def _vector(values: list[float]) -> str:
    return "[" + ",".join(f"{v:.7g}" for v in values) + "]"


class PgVectorStore:
    """Chunks in a PostgreSQL database that has the ``vector`` extension."""

    def __init__(self, connection: Any) -> None:
        self._connection = connection
        with connection.transaction():
            connection.execute(_SCHEMA)

    def replace(self, source: str, chunks: Sequence[Chunk], vectors: Sequence[list[float]]) -> None:
        with self._connection.transaction(), self._connection.cursor() as cursor:
            cursor.execute("delete from chunks where source = %s", (source,))
            cursor.executemany(
                "insert into chunks (source, position, body, embedding) "
                "values (%s, %s, %s, %s::vector)",
                [(c.source, c.position, c.text, _vector(v)) for c, v in zip(chunks, vectors,
                                                                          strict=True)],
            )  # fmt: skip

    def search(self, vector: list[float], limit: int) -> list[Chunk]:
        rows = self._connection.execute(
            "select source, position, body from chunks order by embedding <=> %s::vector limit %s",
            (_vector(vector), limit),
        ).fetchall()
        return [Chunk(*row) for row in rows]
