"""Retrieval ports and scored-chunk contract."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ScoredChunk:
    chunk_id: str
    document_id: str
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)
    score: float = 0.0
    vector_score: float | None = None
    lexical_score: float | None = None
    rerank_score: float | None = None


@dataclass
class RetrievalResult:
    candidates: list[ScoredChunk]
    stages_ms: dict[str, float] = field(default_factory=dict)
    query_variants: list[str] = field(default_factory=list)
    used_rate_filter: bool = False


class ChunkSearcher(Protocol):
    def vector_search(
        self, embedding: list[float], *, limit: int, filters: dict[str, Any] | None = None
    ) -> list[ScoredChunk]: ...

    def lexical_search(
        self, query: str, *, limit: int, filters: dict[str, Any] | None = None
    ) -> list[ScoredChunk]: ...

    def rate_filter(
        self,
        *,
        igi_kind: str | None = None,
        ige_kind: str | None = None,
        igi_min: float | None = None,
        igi_max: float | None = None,
        limit: int = 20,
    ) -> list[ScoredChunk]: ...


class Reranker(Protocol):
    name: str

    def rerank(self, query: str, chunks: list[ScoredChunk], top_k: int) -> list[ScoredChunk]: ...
