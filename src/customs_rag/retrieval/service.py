"""RetrievalService: hybrid vector + lexical search, RRF fusion and rerank."""

from __future__ import annotations

from time import perf_counter
from typing import TYPE_CHECKING

from customs_rag.retrieval.fusion import rrf_fuse
from customs_rag.retrieval.ports import RetrievalResult
from customs_rag.retrieval.rerank import NoopReranker
from customs_rag.shared.config import Settings

if TYPE_CHECKING:
    from customs_rag.classification.schemas import RateFilter
    from customs_rag.corpus.ports import Embedder
    from customs_rag.retrieval.ports import ChunkSearcher, Reranker


def _dedupe_preserving_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    unique: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return unique


class RetrievalService:
    """Orchestrates embedding, hybrid search, RRF fusion and optional rerank."""

    def __init__(
        self,
        searcher: ChunkSearcher,
        embedder: Embedder,
        reranker: Reranker,
        settings: Settings,
    ) -> None:
        self.searcher = searcher
        self.embedder = embedder
        self.reranker = reranker
        self.settings = settings

    def search(
        self,
        query: str,
        *,
        variants: list[str] | None = None,
        top_k: int | None = None,
        rate_filter: RateFilter | None = None,
    ) -> RetrievalResult:
        if rate_filter is not None:
            return self._rate_search(rate_filter, top_k=top_k)
        return self._hybrid_search(query, variants=variants, top_k=top_k)

    def _rate_search(self, rate_filter: RateFilter, *, top_k: int | None) -> RetrievalResult:
        limit = top_k if top_k is not None else self.settings.RETRIEVAL_TOP_K
        started = perf_counter()
        hits = self.searcher.rate_filter(
            igi_kind=rate_filter.igi_kind,
            ige_kind=rate_filter.ige_kind,
            igi_min=rate_filter.igi_min,
            igi_max=rate_filter.igi_max,
            limit=limit,
        )
        stages_ms = {"retrieve": (perf_counter() - started) * 1000.0}
        return RetrievalResult(
            candidates=list(hits)[:limit],
            stages_ms=stages_ms,
            query_variants=[],
            used_rate_filter=True,
        )

    def _hybrid_search(
        self, query: str, *, variants: list[str] | None, top_k: int | None
    ) -> RetrievalResult:
        resolved_top_k = top_k if top_k is not None else self.settings.RETRIEVAL_TOP_K
        variants_used = _dedupe_preserving_order([query, *(variants or [])])

        started = perf_counter()
        embeddings = self.embedder.embed(variants_used)
        search_limit = resolved_top_k * 4
        lists = []
        for variant, embedding in zip(variants_used, embeddings, strict=True):
            lists.append(self.searcher.vector_search(embedding, limit=search_limit))
            lists.append(self.searcher.lexical_search(variant, limit=search_limit))
        fused = rrf_fuse(lists, k=self.settings.RRF_K)
        stages_ms = {"retrieve": (perf_counter() - started) * 1000.0}

        if self.settings.RERANK_ENABLED and not isinstance(self.reranker, NoopReranker):
            rerank_started = perf_counter()
            pool = fused[: resolved_top_k * 3]
            reranked = list(self.reranker.rerank(query, pool, resolved_top_k)) if pool else []
            stages_ms["rerank"] = (perf_counter() - rerank_started) * 1000.0
            candidates = reranked[:resolved_top_k]
        else:
            candidates = fused[:resolved_top_k]

        return RetrievalResult(
            candidates=candidates,
            stages_ms=stages_ms,
            query_variants=variants_used,
            used_rate_filter=False,
        )
