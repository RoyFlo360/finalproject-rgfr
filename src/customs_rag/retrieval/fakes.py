"""Test doubles for the retrieval ports."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from customs_rag.retrieval.ports import ScoredChunk


def _copy_chunk(chunk: ScoredChunk) -> ScoredChunk:
    return replace(chunk, metadata=dict(chunk.metadata or {}))


class FakeSearcher:
    """ChunkSearcher double returning scripted hits and recording every call."""

    def __init__(
        self,
        vector_hits: list[ScoredChunk] | None = None,
        lexical_hits: list[ScoredChunk] | None = None,
        rate_hits: list[ScoredChunk] | None = None,
    ) -> None:
        self.vector_hits = list(vector_hits or [])
        self.lexical_hits = list(lexical_hits or [])
        self.rate_hits = list(rate_hits or [])
        self.calls: list[dict[str, Any]] = []
        self.vector_calls: list[dict[str, Any]] = []
        self.lexical_calls: list[dict[str, Any]] = []
        self.rate_calls: list[dict[str, Any]] = []

    def vector_search(
        self,
        embedding: list[float],
        *,
        limit: int,
        filters: dict[str, Any] | None = None,
    ) -> list[ScoredChunk]:
        call = {
            "method": "vector",
            "embedding": list(embedding),
            "limit": limit,
            "filters": filters,
        }
        self.calls.append(call)
        self.vector_calls.append(call)
        return [_copy_chunk(hit) for hit in self.vector_hits]

    def lexical_search(
        self,
        query: str,
        *,
        limit: int,
        filters: dict[str, Any] | None = None,
    ) -> list[ScoredChunk]:
        call = {"method": "lexical", "query": query, "limit": limit, "filters": filters}
        self.calls.append(call)
        self.lexical_calls.append(call)
        return [_copy_chunk(hit) for hit in self.lexical_hits]

    def rate_filter(
        self,
        *,
        igi_kind: str | None = None,
        ige_kind: str | None = None,
        igi_min: float | None = None,
        igi_max: float | None = None,
        limit: int = 20,
    ) -> list[ScoredChunk]:
        call = {
            "method": "rate",
            "igi_kind": igi_kind,
            "ige_kind": ige_kind,
            "igi_min": igi_min,
            "igi_max": igi_max,
            "limit": limit,
        }
        self.calls.append(call)
        self.rate_calls.append(call)
        return [_copy_chunk(hit) for hit in self.rate_hits]
