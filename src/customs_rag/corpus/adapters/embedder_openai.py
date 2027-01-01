"""OpenAI embeddings adapter with batching and retry on rate limits (lazy import)."""

from __future__ import annotations

import time

from customs_rag.shared.exceptions import EmbedderError

_RETRY_DELAYS: tuple[float, ...] = (0.0, 1.0, 2.0, 4.0)


def _is_rate_limit(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None)
    if status == 429:
        return True
    return "ratelimit" in type(exc).__name__.lower()


class OpenAIEmbedder:
    """Embedding provider adapter: ``text-embedding-3-small`` compatible API."""

    def __init__(self, api_key: str | None, model: str, dims: int, batch_size: int) -> None:
        self.api_key = api_key
        self.model = model
        self.name = model
        self.dims = dims
        self.batch_size = max(1, int(batch_size))
        self._client: object | None = None

    def _get_client(self) -> object:
        if self._client is None:
            try:
                import openai
            except ImportError as exc:  # pragma: no cover - dependency is pinned
                raise EmbedderError("openai package is not installed") from exc
            if not self.api_key:
                raise EmbedderError("OPENAI_API_KEY is not configured")
            self._client = openai.OpenAI(api_key=self.api_key)
        return self._client

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        client = self._get_client()
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start : start + self.batch_size]
            vectors.extend(self._embed_batch(client, batch))
        return vectors

    def _embed_batch(self, client: object, batch: list[str]) -> list[list[float]]:
        last_exc: Exception | None = None
        for attempt, delay in enumerate(_RETRY_DELAYS):
            if delay:
                time.sleep(delay)
            try:
                response = client.embeddings.create(model=self.model, input=batch)  # type: ignore[attr-defined]
                data = sorted(
                    response.data, key=lambda item: getattr(item, "index", 0)
                )
                return [list(item.embedding) for item in data]
            except Exception as exc:  # noqa: BLE001 - provider errors become EmbedderError
                last_exc = exc
                if not _is_rate_limit(exc) or attempt == len(_RETRY_DELAYS) - 1:
                    raise EmbedderError(
                        f"embedding request failed: {type(exc).__name__}"
                    ) from exc
        raise EmbedderError("embedding request failed") from last_exc
