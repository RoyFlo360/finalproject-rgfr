"""Classification response cache: exact (SHA-256 key) + semantic (RediSearch) (spec 018).

The port is deliberately tiny: ``lookup(bucket, normalized_query) -> CacheHit | None``
and ``store(bucket, normalized_query, response)``. Keys never contain query text
(SHA-256 hex only). Every Redis error is logged and degraded to a miss; the cache
is never on the critical path.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import structlog

from customs_rag.classification.schemas import ClassificationResponse

if TYPE_CHECKING:
    from customs_rag.shared.config import Settings

__all__ = [
    "CacheHit",
    "FakeResponseCache",
    "NoopResponseCache",
    "RedisResponseCache",
    "bucket_for",
    "bucket_tag",
    "build_response_cache",
    "exact_key",
]

_SEMANTIC_INDEX = "paca_cache_semantic"
_SEMANTIC_PREFIX = "paca:cache:semantic:"
_EXACT_PREFIX = "paca:cache:v1:exact"


@dataclass
class CacheHit:
    """One cache hit: the stored response plus how it matched."""

    response: ClassificationResponse
    kind: str = "exact"  # exact | semantic
    similarity: float | None = None


def bucket_for(settings: Settings, rate_filter: Any = None) -> str:
    """Cache bucket: prompt version + canonical rate filter (or ``none``)."""
    if rate_filter is None:
        return f"{settings.PROMPT_VERSION}:none"
    payload = rate_filter.model_dump(mode="json") if hasattr(rate_filter, "model_dump") else dict(rate_filter)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return f"{settings.PROMPT_VERSION}:{canonical}"


def exact_key(bucket: str, normalized_query: str) -> str:
    """Exact cache key: the SHA-256 of the normalized query, never the text."""
    digest = hashlib.sha256(normalized_query.encode("utf-8")).hexdigest()
    return f"{_EXACT_PREFIX}:{bucket}:{digest}"


def bucket_tag(bucket: str) -> str:
    """Safe RediSearch TAG token for a bucket (hex only: no ``-``/``:``/spaces).

    The bucket is ``<PROMPT_VERSION>:<rate_filter json>``; ``-`` and ``:`` are
    TAG query operators, so the raw bucket inside ``@bucket:{...}`` is a syntax
    error (found on live Redis Stack). The hash keeps the filter identity
    without query syntax.
    """
    return hashlib.sha256(bucket.encode("utf-8")).hexdigest()


class NoopResponseCache:
    """Cache that stores and returns nothing (CACHE_ENABLED=false, LLM_FAKE)."""

    def lookup(self, bucket: str, normalized_query: str) -> CacheHit | None:
        return None

    def store(
        self, bucket: str, normalized_query: str, response: ClassificationResponse
    ) -> None:
        return None


class FakeResponseCache:
    """In-memory cache for hermetic service tests: exact hits and a scripted semantic hit."""

    def __init__(self, semantic_hit: ClassificationResponse | None = None) -> None:
        self._exact: dict[str, ClassificationResponse] = {}
        self._semantic_hit = semantic_hit
        self.lookups: list[tuple[str, str]] = []
        self.stores: list[tuple[str, str]] = []

    def lookup(self, bucket: str, normalized_query: str) -> CacheHit | None:
        self.lookups.append((bucket, normalized_query))
        stored = self._exact.get(exact_key(bucket, normalized_query))
        if stored is not None:
            return CacheHit(response=stored, kind="exact", similarity=1.0)
        if self._semantic_hit is not None:
            return CacheHit(response=self._semantic_hit, kind="semantic", similarity=0.95)
        return None

    def store(
        self, bucket: str, normalized_query: str, response: ClassificationResponse
    ) -> None:
        self.stores.append((bucket, normalized_query))
        self._exact[exact_key(bucket, normalized_query)] = response.model_copy(deep=True)


class RedisResponseCache:
    """Redis exact + RediSearch semantic cache; every error degrades to a miss."""

    def __init__(
        self,
        settings: Settings,
        embedder: Any,
        *,
        client: Any = None,
    ) -> None:
        self.settings = settings
        self.embedder = embedder
        self._client = client
        self._semantic_ready: bool | None = None

    # --- connection / index ------------------------------------------------
    @property
    def client(self) -> Any:
        if self._client is None:
            from redis import Redis

            timeout = max(0.5, min(2.0, float(self.settings.PROBE_TIMEOUT_SECONDS)))
            self._client = Redis.from_url(
                self.settings.REDIS_URL,
                socket_connect_timeout=timeout,
                socket_timeout=timeout,
                decode_responses=False,
            )
        return self._client

    def _ensure_semantic_index(self) -> bool:
        if self._semantic_ready is not None:
            return self._semantic_ready
        try:
            dims = int(self.settings.EMBEDDING_DIMENSIONS)
            self.client.execute_command(
                "FT.CREATE",
                _SEMANTIC_INDEX,
                "ON",
                "HASH",
                "PREFIX",
                "1",
                _SEMANTIC_PREFIX,
                "SCHEMA",
                "bucket",
                "TAG",
                "result",
                "TEXT",
                "embedding",
                "VECTOR",
                "HNSW",
                "6",
                "TYPE",
                "FLOAT32",
                "DIM",
                str(dims),
                "DISTANCE_METRIC",
                "COSINE",
            )
        except Exception as exc:  # noqa: BLE001 - exists or Redis lacks RediSearch
            message = str(exc).lower()
            if "index already exists" not in message:
                structlog.get_logger().warning(
                    "semantic_cache_unavailable", error_type=type(exc).__name__
                )
                self._semantic_ready = False
                return False
        self._semantic_ready = True
        return True

    # --- port ---------------------------------------------------------------
    def lookup(self, bucket: str, normalized_query: str) -> CacheHit | None:
        exact = self._lookup_exact(bucket, normalized_query)
        if exact is not None:
            return exact
        return self._lookup_semantic(bucket, normalized_query)

    def store(
        self, bucket: str, normalized_query: str, response: ClassificationResponse
    ) -> None:
        try:
            payload = response.model_dump_json()
            self.client.setex(
                exact_key(bucket, normalized_query),
                int(self.settings.CACHE_TTL_SECONDS),
                payload,
            )
        except Exception as exc:  # noqa: BLE001 - cache must never break a request
            structlog.get_logger().warning("cache_unavailable", error_type=type(exc).__name__)
            return
        self._store_semantic(bucket, normalized_query, payload)

    # --- internals ----------------------------------------------------------
    def _lookup_exact(self, bucket: str, normalized_query: str) -> CacheHit | None:
        try:
            raw = self.client.get(exact_key(bucket, normalized_query))
        except Exception as exc:  # noqa: BLE001
            structlog.get_logger().warning("cache_unavailable", error_type=type(exc).__name__)
            return None
        if not raw:
            return None
        if isinstance(raw, (bytes, bytearray)):
            raw = raw.decode("utf-8", "ignore")
        try:
            return CacheHit(
                response=ClassificationResponse.model_validate_json(raw),
                kind="exact",
                similarity=1.0,
            )
        except Exception as exc:  # noqa: BLE001 - malformed entry is a miss
            structlog.get_logger().warning("cache_entry_invalid", error_type=type(exc).__name__)
            return None

    def _lookup_semantic(self, bucket: str, normalized_query: str) -> CacheHit | None:
        if not self._ensure_semantic_index():
            return None
        try:
            import array

            embedding = list(self.embedder.embed([normalized_query])[0])
            vector = array.array("f", embedding).tobytes()
            reply = self.client.execute_command(
                "FT.SEARCH",
                _SEMANTIC_INDEX,
                f"@bucket:{{{bucket_tag(bucket)}}}=>[KNN 1 @embedding $vec AS vector_distance]",
                "PARAMS",
                "2",
                "vec",
                vector,
                "SORTBY",
                "vector_distance",
                "DIALECT",
                "2",
                "RETURN",
                "2",
                "result",
                "vector_distance",
            )
        except Exception as exc:  # noqa: BLE001
            structlog.get_logger().warning("cache_unavailable", error_type=type(exc).__name__)
            return None
        parsed = _parse_search_reply(reply)
        if parsed is None:
            return None
        fields, distance = parsed
        similarity = max(0.0, min(1.0, 1.0 - distance))
        try:
            response = ClassificationResponse.model_validate_json(fields.get("result") or "")
        except Exception:  # noqa: BLE001 - malformed entry is a miss
            return None
        if similarity < float(self.settings.SEMANTIC_CACHE_THRESHOLD):
            return None
        if self.settings.CACHE_LOG_ONLY:
            structlog.get_logger().info(
                "semantic_cache_hit_log_only", bucket=bucket, similarity=round(similarity, 4)
            )
            return None
        structlog.get_logger().info(
            "semantic_cache_hit", bucket=bucket, similarity=round(similarity, 4)
        )
        return CacheHit(response=response, kind="semantic", similarity=round(similarity, 4))

    def _store_semantic(
        self, bucket: str, normalized_query: str, payload: str
    ) -> None:
        if not self._ensure_semantic_index():
            return
        try:
            import array

            embedding = list(self.embedder.embed([normalized_query])[0])
            vector = array.array("f", embedding).tobytes()
            digest = hashlib.sha256(normalized_query.encode("utf-8")).hexdigest()
            key = f"{_SEMANTIC_PREFIX}{bucket}:{digest}"
            self.client.hset(
                key,
                mapping={"bucket": bucket_tag(bucket), "result": payload, "embedding": vector},
            )
            self.client.expire(key, int(self.settings.CACHE_TTL_SECONDS))
        except Exception as exc:  # noqa: BLE001 - cache must never break a request
            structlog.get_logger().warning("cache_unavailable", error_type=type(exc).__name__)


def _decode(value: Any) -> Any:
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", "ignore")
    return value


def _parse_search_reply(reply: Any) -> tuple[dict[str, str], float] | None:
    """Parse a RediSearch reply into fields + vector distance.

    Supports the legacy list reply ``[count, key, [field, value, ...], ...]`` and
    the RESP3 dict reply redis-py 8 returns by default
    (``{"total_results": n, "results": [{"extra_attributes": {...}}]}``); the
    dict shape was found on live Redis Stack and is pinned by a test.
    """
    if isinstance(reply, dict):
        return _parse_dict_reply(reply)
    if not isinstance(reply, (list, tuple)) or len(reply) < 3:
        return None
    try:
        count = int(reply[0])
    except (TypeError, ValueError):
        return None
    if count < 1:
        return None
    body = reply[2]
    if not isinstance(body, (list, tuple)):
        return None
    fields: dict[str, str] = {}
    distance: float | None = None
    for index in range(0, len(body) - 1, 2):
        name = str(_decode(body[index]))
        value = _decode(body[index + 1])
        if name == "vector_distance":
            try:
                distance = float(value)
            except (TypeError, ValueError):
                distance = None
        else:
            fields[name] = str(value)
    if distance is None:
        return None
    return fields, distance


def _parse_dict_reply(reply: dict[Any, Any]) -> tuple[dict[str, str], float] | None:
    """Parse the RESP3 dict reply shape (``total_results`` + ``results``)."""
    decoded = {str(_decode(key)): value for key, value in reply.items()}
    try:
        total = int(decoded.get("total_results") or 0)
    except (TypeError, ValueError):
        return None
    results = decoded.get("results")
    if total < 1 or not isinstance(results, (list, tuple)) or not results:
        return None
    first = results[0]
    if not isinstance(first, dict):
        return None
    attributes = {str(_decode(key)): value for key, value in first.items()}
    extra = attributes.get("extra_attributes")
    if not isinstance(extra, dict):
        return None
    fields: dict[str, str] = {}
    distance: float | None = None
    for raw_name, raw_value in extra.items():
        name = str(_decode(raw_name))
        value = _decode(raw_value)
        if name == "vector_distance":
            try:
                distance = float(value)
            except (TypeError, ValueError):
                distance = None
        else:
            fields[name] = str(value)
    if distance is None:
        return None
    return fields, distance


def build_response_cache(settings: Settings, embedder: Any) -> Any:
    """Noop under LLM_FAKE or CACHE_ENABLED=false; otherwise the Redis adapter."""
    if not settings.CACHE_ENABLED or settings.LLM_FAKE:
        return NoopResponseCache()
    return RedisResponseCache(settings, embedder)
