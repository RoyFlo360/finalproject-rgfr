"""Integration tests: RetrievalService with a scripted searcher, embedder and reranker."""

from __future__ import annotations

from typing import Any

import pytest
from customs_rag.corpus.fakes import FakeEmbedder
from customs_rag.retrieval.fakes import FakeSearcher
from customs_rag.retrieval.rerank import NoopReranker, build_reranker
from customs_rag.retrieval.service import RetrievalService

from customs_rag.classification.schemas import RateFilter
from customs_rag.retrieval.ports import ScoredChunk
from customs_rag.shared.exceptions import RetrievalUnavailableError
from tests.conftest import build_settings

QUERY = "leche en polvo descremada"


def _chunk(chunk_id: str, *, score: float = 0.0) -> ScoredChunk:
    return ScoredChunk(
        chunk_id=chunk_id,
        document_id=f"doc_{chunk_id}",
        text=f"text of {chunk_id}",
        metadata={"code": chunk_id},
        score=score,
    )


class _ScriptedSearcher:
    """ChunkSearcher double that records the arguments of every call."""

    def __init__(
        self,
        *,
        vector_hits: list[ScoredChunk] | None = None,
        lexical_hits: list[ScoredChunk] | None = None,
        rate_hits: list[ScoredChunk] | None = None,
    ) -> None:
        self.vector_hits = list(vector_hits or [])
        self.lexical_hits = list(lexical_hits or [])
        self.rate_hits = list(rate_hits or [])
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
        self.vector_calls.append(
            {"embedding": list(embedding), "limit": limit, "filters": filters}
        )
        return list(self.vector_hits)

    def lexical_search(
        self,
        query: str,
        *,
        limit: int,
        filters: dict[str, Any] | None = None,
    ) -> list[ScoredChunk]:
        self.lexical_calls.append({"query": query, "limit": limit, "filters": filters})
        return list(self.lexical_hits)

    def rate_filter(
        self,
        *,
        igi_kind: str | None = None,
        ige_kind: str | None = None,
        igi_min: float | None = None,
        igi_max: float | None = None,
        limit: int = 20,
    ) -> list[ScoredChunk]:
        self.rate_calls.append(
            {
                "igi_kind": igi_kind,
                "ige_kind": ige_kind,
                "igi_min": igi_min,
                "igi_max": igi_max,
                "limit": limit,
            }
        )
        return list(self.rate_hits)


class _ReverseReranker:
    """Reranker double: reverses the fused order and records the call."""

    name = "spy-reverse"

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def rerank(self, query: str, chunks: list[ScoredChunk], top_k: int) -> list[ScoredChunk]:
        self.calls.append(
            {"query": query, "chunk_ids": [chunk.chunk_id for chunk in chunks], "top_k": top_k}
        )
        return list(reversed(chunks))[:top_k]


class _FailingSearcher(_ScriptedSearcher):
    def vector_search(
        self,
        embedding: list[float],
        *,
        limit: int,
        filters: dict[str, Any] | None = None,
    ) -> list[ScoredChunk]:
        raise RetrievalUnavailableError("vector store down")


def _service(
    searcher: Any,
    *,
    embedder: Any | None = None,
    reranker: Any | None = None,
    **settings_overrides: Any,
) -> RetrievalService:
    return RetrievalService(
        searcher,
        embedder if embedder is not None else FakeEmbedder(),
        reranker if reranker is not None else NoopReranker(),
        build_settings(**settings_overrides),
    )


def test_search_merges_vector_and_lexical_results_with_rrf() -> None:
    searcher = FakeSearcher(
        vector_hits=[_chunk("chunk_v1", score=0.9), _chunk("chunk_v2", score=0.8)],
        lexical_hits=[_chunk("chunk_v2", score=12.0), _chunk("chunk_l3", score=8.0)],
    )
    service = RetrievalService(searcher, FakeEmbedder(), NoopReranker(), build_settings())

    result = service.search(QUERY)

    assert result.used_rate_filter is False
    assert "retrieve" in result.stages_ms
    assert isinstance(result.stages_ms["retrieve"], (int, float))
    assert len(result.candidates) <= build_settings().RETRIEVAL_TOP_K
    assert [candidate.chunk_id for candidate in result.candidates] == [
        "chunk_v2",
        "chunk_v1",
        "chunk_l3",
    ]
    assert result.candidates[0].score == pytest.approx(1 / 61 + 1 / 62)
    assert result.candidates[1].score == pytest.approx(1 / 61)
    assert result.candidates[2].score == pytest.approx(1 / 62)
    assert all(candidate.score > 0 for candidate in result.candidates)
    assert len(searcher.calls) >= 2


def test_duplicate_variant_is_embedded_and_searched_once() -> None:
    embedder = FakeEmbedder()
    searcher = _ScriptedSearcher(
        vector_hits=[_chunk("chunk_v1")], lexical_hits=[_chunk("chunk_l1")]
    )
    service = _service(searcher, embedder=embedder)

    result = service.search(QUERY, variants=[QUERY])

    assert result.query_variants == [QUERY]
    assert len(embedder.calls) == 1
    assert embedder.texts_embedded == 1
    assert len(searcher.vector_calls) == 1
    assert len(searcher.lexical_calls) == 1


def test_distinct_variants_are_all_embedded_and_searched() -> None:
    embedder = FakeEmbedder()
    searcher = _ScriptedSearcher(
        vector_hits=[_chunk("chunk_v1")], lexical_hits=[_chunk("chunk_l1")]
    )
    service = _service(searcher, embedder=embedder)
    other = "leche descremada"

    result = service.search(QUERY, variants=[other, QUERY, other])

    assert result.query_variants == [QUERY, other]
    assert embedder.texts_embedded == 2
    assert len(searcher.vector_calls) == 2
    assert len(searcher.lexical_calls) == 2
    assert {call["query"] for call in searcher.lexical_calls} == {QUERY, other}


def test_rate_filter_bypasses_semantic_search_and_embedding() -> None:
    embedder = FakeEmbedder()
    reranker = _ReverseReranker()
    searcher = _ScriptedSearcher(rate_hits=[_chunk("chunk_r1"), _chunk("chunk_r2")])
    service = _service(searcher, embedder=embedder, reranker=reranker)

    result = service.search(
        "productos exentos de IGI", rate_filter=RateFilter(igi_kind="exento")
    )

    assert result.used_rate_filter is True
    assert len(searcher.rate_calls) == 1
    assert searcher.rate_calls[0]["igi_kind"] == "exento"
    assert searcher.vector_calls == []
    assert searcher.lexical_calls == []
    assert embedder.calls == []
    assert embedder.texts_embedded == 0
    assert reranker.calls == []
    assert [candidate.chunk_id for candidate in result.candidates] == [
        "chunk_r1",
        "chunk_r2",
    ]


def test_noop_reranker_preserves_the_fused_order() -> None:
    searcher = _ScriptedSearcher(
        vector_hits=[_chunk("chunk_c1"), _chunk("chunk_c2"), _chunk("chunk_c3")]
    )
    service = _service(searcher, reranker=NoopReranker())

    result = service.search(QUERY)

    assert [candidate.chunk_id for candidate in result.candidates] == [
        "chunk_c1",
        "chunk_c2",
        "chunk_c3",
    ]


def test_reranker_is_applied_when_it_is_not_the_noop() -> None:
    reranker = _ReverseReranker()
    searcher = _ScriptedSearcher(
        vector_hits=[_chunk("chunk_c1"), _chunk("chunk_c2"), _chunk("chunk_c3")]
    )
    service = _service(
        searcher, reranker=reranker, RETRIEVAL_TOP_K=2, RERANK_ENABLED=True
    )

    result = service.search(QUERY)

    assert len(reranker.calls) == 1
    assert reranker.calls[0]["query"] == QUERY
    assert len(reranker.calls[0]["chunk_ids"]) <= 2 * 3
    assert len(result.candidates) == 2
    assert [candidate.chunk_id for candidate in result.candidates] == [
        "chunk_c3",
        "chunk_c2",
    ]


def test_empty_results_return_empty_candidates() -> None:
    service = _service(_ScriptedSearcher())

    result = service.search(QUERY)

    assert result.candidates == []
    assert result.used_rate_filter is False
    assert "retrieve" in result.stages_ms


def test_searcher_failure_propagates_retrieval_unavailable_error() -> None:
    service = _service(_FailingSearcher())

    with pytest.raises(RetrievalUnavailableError):
        service.search(QUERY)


def test_top_k_override_is_respected_in_results_and_search_limits() -> None:
    searcher = _ScriptedSearcher(
        vector_hits=[_chunk(f"chunk_v{index}") for index in range(6)]
    )
    service = _service(searcher, RETRIEVAL_TOP_K=8)

    result = service.search(QUERY, top_k=3)

    assert len(result.candidates) == 3
    assert [candidate.chunk_id for candidate in result.candidates] == [
        "chunk_v0",
        "chunk_v1",
        "chunk_v2",
    ]
    assert searcher.vector_calls[0]["limit"] == 12
    assert searcher.lexical_calls[0]["limit"] == 12


def test_default_top_k_comes_from_settings() -> None:
    searcher = _ScriptedSearcher(
        vector_hits=[_chunk(f"chunk_v{index}") for index in range(5)]
    )
    service = _service(searcher, RETRIEVAL_TOP_K=2)

    result = service.search(QUERY)

    assert len(result.candidates) == 2
    assert searcher.vector_calls[0]["limit"] == 8


def test_query_variants_lists_the_variants_used() -> None:
    service = _service(_ScriptedSearcher())
    other = "leche descremada"

    result = service.search(QUERY, variants=[other])

    assert result.query_variants == [QUERY, other]


def test_build_reranker_is_a_noop_when_rerank_is_disabled() -> None:
    reranker = build_reranker(build_settings(RERANK_ENABLED=False))

    assert isinstance(reranker, NoopReranker)
