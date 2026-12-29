"""Rerankers: noop, deterministic fake, lazy cross-encoder and the factory."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import structlog

from customs_rag.retrieval.ports import Reranker, ScoredChunk
from customs_rag.shared.config import Settings


class NoopReranker:
    """Keeps the fused order; used when reranking is disabled or unavailable."""

    name = "noop"

    def rerank(self, query: str, chunks: list[ScoredChunk], top_k: int) -> list[ScoredChunk]:
        return list(chunks)[:top_k]


class FakeReranker:
    """Deterministic test double: reverses the input when ``reverse=True``."""

    def __init__(self, reverse: bool = False) -> None:
        self.reverse = reverse
        self.name = "fake-reverse" if reverse else "fake"
        self.calls: list[dict[str, Any]] = []

    def rerank(self, query: str, chunks: list[ScoredChunk], top_k: int) -> list[ScoredChunk]:
        self.calls.append(
            {"query": query, "chunk_ids": [chunk.chunk_id for chunk in chunks], "top_k": top_k}
        )
        ordered = list(reversed(chunks)) if self.reverse else list(chunks)
        return ordered[:top_k]


class CrossEncoderReranker:
    """Cross-encoder reranker; imports ``sentence_transformers`` lazily at construction."""

    def __init__(self, model_name: str) -> None:
        try:
            from sentence_transformers import CrossEncoder
        except ImportError as exc:
            raise ImportError(
                "sentence_transformers is required for CrossEncoderReranker"
            ) from exc
        self.model_name = model_name
        self.name = f"cross-encoder:{model_name}"
        self._cross_encoder_cls: Any = CrossEncoder
        self._model: Any | None = None

    def _get_model(self) -> Any:
        if self._model is None:
            self._model = self._cross_encoder_cls(self.model_name)
        return self._model

    def rerank(self, query: str, chunks: list[ScoredChunk], top_k: int) -> list[ScoredChunk]:
        if not chunks:
            return []
        model = self._get_model()
        scores = model.predict([(query, chunk.text) for chunk in chunks])
        scored = [
            replace(chunk, rerank_score=float(score))
            for chunk, score in zip(chunks, scores, strict=True)
        ]
        scored.sort(key=lambda chunk: -(chunk.rerank_score or 0.0))
        return scored[:top_k]


def build_reranker(settings: Settings) -> Reranker:
    """Return the configured reranker, falling back to ``NoopReranker``."""
    if not settings.RERANK_ENABLED:
        return NoopReranker()
    try:
        return CrossEncoderReranker(settings.RERANK_MODEL)
    except Exception as exc:  # noqa: BLE001 - any model/import failure degrades to noop
        structlog.get_logger().warning(
            "reranker_unavailable",
            model=settings.RERANK_MODEL,
            error_type=type(exc).__name__,
        )
        return NoopReranker()
