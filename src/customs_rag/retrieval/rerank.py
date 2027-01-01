"""Rerankers: noop, deterministic fake, lazy cross-encoder and the factory."""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass, replace
from typing import Any

import structlog

from customs_rag.retrieval.ports import Reranker, ScoredChunk
from customs_rag.shared.config import Settings


@dataclass
class RerankerStatus:
    """Live state of the cross-encoder model load (spec 027).

    ``state``: ``disabled`` (RERANK_ENABLED=false), ``pending`` (not loaded yet),
    ``downloading`` (weights download in progress), ``ready`` (model loaded) or
    ``unavailable`` (import or load failed; the no-op reranker is in use).
    """

    state: str = "pending"
    model: str = ""
    downloaded_bytes: int = 0
    total_bytes: int = 0
    detail: str = ""

    @property
    def progress(self) -> float | None:
        if self.total_bytes > 0:
            return round(min(1.0, self.downloaded_bytes / self.total_bytes), 4)
        return None

    def as_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.state != "disabled",
            "model": self.model,
            "state": self.state,
            "progress": self.progress,
            "downloaded_bytes": self.downloaded_bytes,
            "total_bytes": self.total_bytes,
            "detail": self.detail,
        }


_STATUS_LOCK = threading.Lock()


def _progress_tqdm(status: RerankerStatus) -> type:
    """A tqdm subclass that records the bytes of the ``Downloading`` bar (spec 027)."""
    from tqdm.auto import tqdm as base_tqdm

    class _ProgressTqdm(base_tqdm):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            desc = str(kwargs.get("desc") or "")
            self._bytes_bar = desc.startswith("Downloading")
            self._seen = 0
            super().__init__(*args, **kwargs)

        def update(self, n: int | float = 1) -> Any:
            if self._bytes_bar:
                self._seen += int(n or 0)
                with _STATUS_LOCK:
                    status.downloaded_bytes = max(status.downloaded_bytes, self._seen)
                    status.total_bytes = max(status.total_bytes, int(self.total or 0))
            return super().update(n)

    return _ProgressTqdm



def _sigmoid(value: float) -> float:
    """Map a raw cross-encoder logit to a 0..1 relevance score (spec 026).

    The mmarco cross-encoder has a single label and an identity output
    activation, so ``predict`` returns raw logits (roughly -10..10). The
    confidence rubric clamps ``rerank_score`` to 0..1; clamping a logit
    saturated every positive pair to 1.0. The sigmoid keeps it graded and
    order-preserving.
    """
    if value >= 0:
        return 1.0 / (1.0 + math.exp(-value))
    z = math.exp(value)
    return z / (1.0 + z)


class NoopReranker:
    """Keeps the fused order; used when reranking is disabled or unavailable."""

    name = "noop"

    def __init__(self, status: RerankerStatus | None = None) -> None:
        self.status = status or RerankerStatus(state="disabled")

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

    def __init__(
        self, model_name: str, status: RerankerStatus | None = None
    ) -> None:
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
        self.status = status or RerankerStatus(state="pending", model=model_name)
        self._load_lock = threading.Lock()

    def _get_model(self) -> Any:
        if self._model is None:
            with self._load_lock:
                if self._model is None:
                    self._model = self._cross_encoder_cls(self.model_name)
                    with _STATUS_LOCK:
                        self.status.state = "ready"
                        self.status.detail = ""
        return self._model

    def _download_weights(self) -> None:
        """Download the model files into the HF cache with byte progress (spec 027)."""
        try:
            from huggingface_hub import snapshot_download
        except ImportError:
            return  # CrossEncoder will download on load the usual way
        snapshot_download(self.model_name, tqdm_class=_progress_tqdm(self.status))

    def prefetch(self) -> RerankerStatus:
        """Warm the model (download + load) in the calling thread; never raises.

        Called from the API startup lifespan in a background thread so the first
        request does not pay the download. A failure marks the status
        ``unavailable``; requests then use the fused order.
        """
        if self._model is not None:
            with _STATUS_LOCK:
                self.status.state = "ready"
            return self.status
        with _STATUS_LOCK:
            self.status.state = "downloading"
            self.status.detail = ""
        try:
            self._download_weights()
            self._get_model()
        except Exception as exc:  # noqa: BLE001 - startup prefetch must never crash
            with _STATUS_LOCK:
                self.status.state = "unavailable"
                self.status.detail = type(exc).__name__
            structlog.get_logger().warning(
                "reranker_prefetch_failed",
                model=self.model_name,
                error_type=type(exc).__name__,
            )
            return self.status
        with _STATUS_LOCK:
            self.status.state = "ready"
            if self.status.total_bytes:
                self.status.downloaded_bytes = self.status.total_bytes
        return self.status

    def rerank(self, query: str, chunks: list[ScoredChunk], top_k: int) -> list[ScoredChunk]:
        if not chunks:
            return []
        try:
            model = self._get_model()
            scores = model.predict([(query, chunk.text) for chunk in chunks])
        except Exception as exc:  # noqa: BLE001 - degrade to fused order, never 500
            with _STATUS_LOCK:
                self.status.state = "unavailable"
                self.status.detail = type(exc).__name__
            structlog.get_logger().warning(
                "reranker_failed", model=self.model_name, error_type=type(exc).__name__
            )
            return list(chunks)[:top_k]
        scored = [
            replace(chunk, rerank_score=_sigmoid(float(score)))
            for chunk, score in zip(chunks, scores, strict=True)
        ]
        scored.sort(key=lambda chunk: -(chunk.rerank_score or 0.0))
        return scored[:top_k]


def build_reranker(settings: Settings) -> Reranker:
    """Return the configured reranker, falling back to ``NoopReranker``."""
    if not settings.RERANK_ENABLED:
        return NoopReranker(RerankerStatus(state="disabled", model=settings.RERANK_MODEL))
    try:
        return CrossEncoderReranker(settings.RERANK_MODEL)
    except Exception as exc:  # noqa: BLE001 - any model/import failure degrades to noop
        structlog.get_logger().warning(
            "reranker_unavailable",
            model=settings.RERANK_MODEL,
            error_type=type(exc).__name__,
        )
        return NoopReranker(
            RerankerStatus(state="unavailable", model=settings.RERANK_MODEL, detail=type(exc).__name__)
        )
