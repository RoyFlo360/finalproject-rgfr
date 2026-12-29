"""Unit tests: classification response cache port, keys, Redis adapter (spec 018)."""

from __future__ import annotations

from typing import Any

from customs_rag.classification.cache import (
    CacheHit,
    FakeResponseCache,
    NoopResponseCache,
    RedisResponseCache,
    bucket_for,
    bucket_tag,
    build_response_cache,
    exact_key,
)
from customs_rag.classification.schemas import (
    ClassificationRequest,
    ClassificationResponse,
    RateFilter,
)
from tests.conftest import build_settings


def _response(code: str = "04021001") -> ClassificationResponse:
    return ClassificationResponse(
        request_id="req_1", trace_id="tr_1", status="answered", abstained=False,
        result={"code": code, "formatted_code": "0402.10.01", "level": "fraccion8",
                "description": "Leche en polvo o en pastillas."},
        generation={"model": "deepseek/deepseek-flash", "cache_hit": "miss"},
    )


class _FakeRedis:
    """Minimal Redis double: strings, hashes and a scripted FT.SEARCH reply."""

    def __init__(self, *, search_reply: Any = None, error: Exception | None = None) -> None:
        self.store: dict[str, Any] = {}
        self.ttls: dict[str, int] = {}
        self.search_reply = search_reply
        self.search_calls: list[tuple] = []
        self.error = error

    def get(self, key: str) -> Any:
        if self.error:
            raise self.error
        return self.store.get(key)

    def setex(self, key: str, ttl: int, value: Any) -> None:
        if self.error:
            raise self.error
        self.store[key] = value
        self.ttls[key] = ttl

    def hset(self, key: str, mapping: dict[str, Any]) -> None:
        self.store[key] = dict(mapping)

    def expire(self, key: str, ttl: int) -> None:
        self.ttls[key] = ttl

    def execute_command(self, *args: Any) -> Any:
        if args[0] == "FT.SEARCH":
            self.search_calls.append(args)
            if self.error:
                raise self.error
            return self.search_reply
        return "OK"


class _Embedder:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [[0.1, 0.2, 0.3] for _ in texts]


def test_bucket_for_includes_prompt_version_and_rate_filter() -> None:
    settings = build_settings(PROMPT_VERSION="classify-v1")
    assert bucket_for(settings, None) == "classify-v1:none"
    bucket_a = bucket_for(settings, RateFilter(igi_kind="exento"))
    bucket_b = bucket_for(settings, RateFilter(igi_kind="ad_valorem"))
    assert bucket_a != bucket_b and bucket_a.startswith("classify-v1:")


def test_exact_key_hashes_the_query_and_never_contains_it() -> None:
    key = exact_key("classify-v1:none", "leche en polvo descremada")
    assert key.startswith("paca:cache:v1:exact:classify-v1:none:")
    assert "leche" not in key and len(key.rsplit(":", 1)[1]) == 64
    assert key == exact_key("classify-v1:none", "leche en polvo descremada")


def test_noop_cache_never_hits_or_stores() -> None:
    cache = NoopResponseCache()
    cache.store("b", "leche en polvo descremada", _response())
    assert cache.lookup("b", "leche en polvo descremada") is None


def test_fake_cache_exact_hit_and_scripted_semantic_hit() -> None:
    cache = FakeResponseCache()
    assert cache.lookup("b", "leche en polvo descremada") is None
    cache.store("b", "leche en polvo descremada", _response())
    hit = cache.lookup("b", "leche en polvo descremada")
    assert isinstance(hit, CacheHit) and hit.kind == "exact" and hit.similarity == 1.0
    assert cache.lookup("other-bucket", "leche en polvo descremada") is None

    semantic = FakeResponseCache(semantic_hit=_response("04021099"))
    hit = semantic.lookup("b", "otra consulta distinta")
    assert hit is not None and hit.kind == "semantic" and hit.similarity == 0.95


def test_redis_exact_store_and_lookup_round_trip_with_ttl() -> None:
    settings = build_settings(CACHE_TTL_SECONDS=123)
    client = _FakeRedis()
    cache = RedisResponseCache(settings, _Embedder(), client=client)
    response = _response()
    cache.store("b", "leche en polvo descremada", response)
    key = exact_key("b", "leche en polvo descremada")
    assert client.ttls[key] == 123
    hit = cache.lookup("b", "leche en polvo descremada")
    assert hit is not None and hit.kind == "exact"
    assert hit.response.result is not None and hit.response.result.code == "04021001"


def test_redis_malformed_entry_is_a_miss_not_an_error() -> None:
    client = _FakeRedis()
    key = exact_key("b", "leche en polvo descremada")
    client.store[key] = "{not json"
    cache = RedisResponseCache(build_settings(), _Embedder(), client=client)
    assert cache.lookup("b", "leche en polvo descremada") is None


def test_redis_error_is_swallowed_into_a_miss() -> None:
    client = _FakeRedis(error=ConnectionError("redis down"))
    cache = RedisResponseCache(build_settings(), _Embedder(), client=client)
    assert cache.lookup("b", "leche en polvo descremada") is None
    cache.store("b", "leche en polvo descremada", _response())  # must not raise


def test_semantic_hit_above_threshold_returns_response() -> None:
    settings = build_settings(SEMANTIC_CACHE_THRESHOLD=0.92)
    payload = _response("04021099").model_dump_json()
    reply = [1, "paca:cache:semantic:b:abc", ["bucket", "b", "result", payload,
                                               "vector_distance", "0.02"]]
    client = _FakeRedis(search_reply=reply)
    cache = RedisResponseCache(settings, _Embedder(), client=client)
    hit = cache.lookup("b", "otra consulta")
    assert hit is not None and hit.kind == "semantic" and hit.similarity == 0.98
    assert hit.response.result is not None and hit.response.result.code == "04021099"
    assert client.search_calls and f"@bucket:{{{bucket_tag('b')}}}" in str(client.search_calls[0])


def test_semantic_hit_below_threshold_is_a_miss() -> None:
    settings = build_settings(SEMANTIC_CACHE_THRESHOLD=0.92)
    payload = _response("04021099").model_dump_json()
    reply = [1, "k", ["bucket", "b", "result", payload, "vector_distance", "0.5"]]
    cache = RedisResponseCache(settings, _Embedder(), client=_FakeRedis(search_reply=reply))
    assert cache.lookup("b", "otra consulta") is None


def test_cache_log_only_never_returns_a_semantic_hit() -> None:
    settings = build_settings(SEMANTIC_CACHE_THRESHOLD=0.92, CACHE_LOG_ONLY=True)
    payload = _response("04021099").model_dump_json()
    reply = [1, "k", ["bucket", "b", "result", payload, "vector_distance", "0.01"]]
    cache = RedisResponseCache(settings, _Embedder(), client=_FakeRedis(search_reply=reply))
    assert cache.lookup("b", "otra consulta") is None


def test_build_response_cache_is_noop_when_disabled_or_fake_llm() -> None:
    assert isinstance(
        build_response_cache(build_settings(CACHE_ENABLED=False, LLM_FAKE=False), _Embedder()),
        NoopResponseCache,
    )
    assert isinstance(
        build_response_cache(build_settings(CACHE_ENABLED=True, LLM_FAKE=True), _Embedder()),
        NoopResponseCache,
    )
    assert isinstance(
        build_response_cache(build_settings(CACHE_ENABLED=True, LLM_FAKE=False), _Embedder()),
        RedisResponseCache,
    )


def test_store_semantic_uses_bucket_and_hash_in_the_key() -> None:
    client = _FakeRedis()
    cache = RedisResponseCache(build_settings(), _Embedder(), client=client)
    cache.store("b", "leche en polvo descremada", _response())
    semantic_keys = [k for k in client.store if k.startswith("paca:cache:semantic:")]
    assert len(semantic_keys) == 1
    assert "leche" not in semantic_keys[0] and semantic_keys[0].startswith("paca:cache:semantic:b:")


def test_semantic_hit_parses_the_resp3_dict_reply_shape() -> None:
    # Live Redis Stack with redis-py 8 returns a dict reply, not the legacy list.
    settings = build_settings(SEMANTIC_CACHE_THRESHOLD=0.92)
    payload = _response("04021099").model_dump_json()
    reply = {
        b"attributes": [],
        b"total_results": 1,
        b"format": b"STRING",
        b"results": [
            {
                b"id": b"paca:cache:semantic:b:abc",
                b"extra_attributes": {
                    b"vector_distance": b"1.49011611938e-06",
                    b"result": payload.encode("utf-8"),
                    b"bucket": b"b" * 64,
                },
                b"values": [],
            }
        ],
        b"warning": [],
    }
    cache = RedisResponseCache(settings, _Embedder(), client=_FakeRedis(search_reply=reply))
    hit = cache.lookup("b", "otra consulta")
    assert hit is not None and hit.kind == "semantic"
    assert hit.response.result is not None and hit.response.result.code == "04021099"
    assert hit.similarity is not None and hit.similarity > 0.999


def test_semantic_dict_reply_with_zero_results_is_a_miss() -> None:
    settings = build_settings(SEMANTIC_CACHE_THRESHOLD=0.92)
    reply = {b"total_results": 0, b"results": [], b"format": b"STRING"}
    cache = RedisResponseCache(settings, _Embedder(), client=_FakeRedis(search_reply=reply))
    assert cache.lookup("b", "otra consulta") is None


def test_bucket_tag_is_a_redisearch_safe_token_for_real_buckets() -> None:
    # Live Redis Stack rejected the raw bucket: `@bucket:{classify-v1:none}` is a
    # TAG syntax error because '-' and ':' are operators. The tag must be hex-only.
    settings = build_settings(PROMPT_VERSION="classify-v1")
    for bucket in (bucket_for(settings, None), bucket_for(settings, RateFilter(igi_kind="exento"))):
        tag = bucket_tag(bucket)
        assert len(tag) == 64 and all(c in "0123456789abcdef" for c in tag)
        assert "-" not in tag and ":" not in tag and "{" not in tag
    assert bucket_tag("classify-v1:none") == bucket_tag("classify-v1:none")
    assert bucket_tag("classify-v1:none") != bucket_tag("classify-v2:none")


def test_store_semantic_writes_the_safe_bucket_tag_not_the_raw_bucket() -> None:
    client = _FakeRedis()
    cache = RedisResponseCache(build_settings(), _Embedder(), client=client)
    cache.store("classify-v1:none", "leche en polvo descremada", _response())
    semantic_hashes = [v for k, v in client.store.items() if k.startswith("paca:cache:semantic:")]
    assert len(semantic_hashes) == 1
    assert semantic_hashes[0]["bucket"] == bucket_tag("classify-v1:none")


def test_classification_request_does_not_need_cache_fields() -> None:
    request = ClassificationRequest(query="leche en polvo descremada")
    assert request.rate_filter is None
