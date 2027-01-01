# 018 — Redis exact + semantic classification response cache

- **Status:** Implemented
- **Date:** 2026-12-29
- **Scope:** `src/customs_rag/classification/cache.py` (new), `src/customs_rag/classification/service.py`, `src/customs_rag/shared/config.py`, `src/customs_rag/shared/dependencies.py`, `tests/unit/test_response_cache.py` (new), `tests/integration/test_cache_classification.py` (new), `docs/retrieval.md`, `docs/classification.md`, `docs/data-flows.md`, `docs/observability.md`, `docs/architecture.md`, `docs/operations.md`, `docs/technologies.md`, `docs/decisions.md`, `rules/security.md`, `README.md`, `AGENTS.md`, `specs/README.md`
- **Supersedes / Superseded by:** — (implements the Redis cache item marked PLANNED in docs; settings `CACHE_ENABLED`, `SEMANTIC_CACHE_THRESHOLD`, `CACHE_TTL_SECONDS` already exist)

## Problem

`Settings` has `CACHE_ENABLED=true`, `SEMANTIC_CACHE_THRESHOLD=0.92` and
`CACHE_TTL_SECONDS=86400`, and compose runs `redis/redis-stack`, but nothing in
the request path reads or writes a cache: every classification call pays the
provider. `generation.cache_hit` is hard-coded `"miss"`.

## Goals

- A `ResponseCache` port in `classification/cache.py` with:
  - `NoopResponseCache` (default in hermetic/unit paths),
  - `FakeResponseCache` (in-memory, supports exact hits and a scripted semantic
    hit for tests),
  - `RedisResponseCache` (real adapter: exact key + RediSearch cosine index,
    lazy redis client, TTL from settings, every Redis error logged and degraded
    to a miss).
- `ClassificationService` accepts an optional `cache` keyword (default `None` =
  no cache) and:
  - looks up after the deterministic scope gate and before reformulation, so a
    refusal never reads or writes cache; bucket = `PROMPT_VERSION` + canonical
    `rate_filter` (or `none`);
  - on a hit returns a copy of the stored response with the current
    `request_id`/`trace_id`/`review.endpoint`, `generation.cache_hit="hit"`, and
    a `cache` trace stage (`hit`, `kind`: `exact`|`semantic`, `similarity`);
  - records a `cache` trace stage on a miss too (`hit=false`);
  - stores `answered` and `abstained` responses (not `no_evidence`, not
    refusals) with the configured TTL;
  - never stores or returns query text in a key (keys are SHA-256 hashes).
- `CACHE_LOG_ONLY: bool = False` setting: semantic hits are logged as
  `semantic_cache_hit_log_only` but not returned (calibration).
- `build_response_cache(settings, embedder)` factory: `NoopResponseCache` when
  `CACHE_ENABLED=false`; otherwise a `RedisResponseCache` over
  `settings.REDIS_URL` with the `Embedder` port. `get_classification_service`
  wires it when `CACHE_ENABLED` and not `LLM_FAKE`; tests keep `Noop`.
- Redis unavailable at request time → warning `cache_unavailable`, normal
  uncached pipeline, never an error.

## Non-goals

- No cache of retrieval results or ingest runs; only the classification response.
- No provider prompt-caching changes.
- No new endpoint or UI change; `generation.cache_hit` already exists.

## Design

- `classification/cache.py`:
  - `CacheHit(response: ClassificationResponse, kind: str, similarity: float | None)`.
  - `bucket_for(settings, rate_filter) -> str`: `f"{settings.PROMPT_VERSION}:{rate_filter_json}"`.
  - `exact_key(bucket, normalized_query) -> str`:
    `paca:cache:v1:exact:{bucket}:{sha256(normalized_query)}`.
  - `RedisResponseCache(settings, embedder, *, client=None)`:
    - client is `redis.Redis.from_url(settings.REDIS_URL, socket_timeout=…,
      socket_connect_timeout=…)` lazily on first use;
    - `lookup`: exact `GET` → `ClassificationResponse.model_validate_json`;
      on miss, semantic `FT.SEARCH` on index `paca_cache_semantic` (prefix
      `paca:cache:semantic:`, fields `bucket` TAG, `result` TEXT, `embedding`
      VECTOR FLOAT32 dims `EMBEDDING_DIMENSIONS` cosine) with
      `Tag("bucket") == bucket`, top 1; similarity = `1 - vector_distance`;
      accept when `>= SEMANTIC_CACHE_THRESHOLD`; return miss when below or
      `CACHE_LOG_ONLY` (log the score);
    - `store`: `SETEX` exact key (TTL) and `HSET` semantic hash
      (`bucket`, `result` JSON, `embedding` float32 bytes) + `EXPIRE`;
    - index creation is attempted once lazily, failure degrades to exact-only
      with a warning;
    - all exceptions caught → `cache_unavailable` warning + miss.
  - `FakeResponseCache` mirrors exact/semantic for hermetic service tests.
- `ClassificationService`: optional `cache` parameter; helper `_cached_lookup`
  and `_cached_store`; bucket from settings/request; no cache call when
  `self.cache is None`.
- Factory wiring in `shared/dependencies.py` after the module exists; tests
  build the service directly with `FakeResponseCache`.
- Alternative rejected: cache at the HTTP router — it would bypass `cache_hit`
  in the contract and duplicate idempotency logic; service-level is the seam the
  answer contract already exposes.

## Contract

```text
POST /v1/classify (same query twice, cache enabled + Redis)
  1st response: generation.cache_hit="miss"; trace has cache hit=false
  2nd response: generation.cache_hit="hit"; same result/candidates;
                request_id/trace_id are the current request's;
                no reformulation/generation LLM call is made

semantic hit: query > threshold 0.92 → hit, kind="semantic"
CACHE_LOG_ONLY=true → semantic hit logged, lookup returns miss
Redis down → 200 normal uncached response, warning cache_unavailable
CACHE_ENABLED=false → no cache reads/writes
```

## Tests

- Unit (`tests/unit/test_response_cache.py`): bucket/key shape hashes query;
  `FakeResponseCache` exact/semantic; `Noop`; `RedisResponseCache` with a fake
  client (exact get/setex TTL, malformed JSON → miss, Redis error → miss,
  semantic below/above threshold, `CACHE_LOG_ONLY`, bucket isolation, no query
  text in keys); `build_response_cache` returns Noop when disabled.
- Integration (`tests/integration/test_cache_classification.py`): service with
  `FakeResponseCache` — second identical query returns hit with no second LLM
  call, current ids echoed, `generation.cache_hit="hit"`; different query miss;
  refusal never touches the cache; `no_evidence` not stored; miss trace stage.
- Security: cache key is a hash (no query text); cached response contains no
  cross-request `request_id`/`trace_id`; errors logged without query text.
- Performance: hit path makes 0 LLM/embedder calls except the semantic lookup
  embedding when exact misses.

## Verification

Verified 2026-12-29 (Windows, uv, Python 3.14):

- `uv run pytest -q tests/unit/test_response_cache.py tests/integration/test_cache_classification.py`
  → 22 passed (17 unit + 5 integration).
- `uv run pytest -q` → **765 passed, 9 skipped**.
- `uv run ruff check --no-cache .` → All checks passed!
- `docker compose config --quiet` → exit 0.

Live compose stack (2026-12-29, rebuilt image `customs-rag:local`, four services healthy):

- `POST /v1/classify` for a new query → `generation.cache_hit="miss"`; the same
  query again → `generation.cache_hit="hit"`, trace file shows
  `cache hit=true kind=exact similarity=1` and no provider call; `GET /v1/usage`
  booked `calls: 2, cache_hits: 1` with the miss's tokens/cost only.
- A near-duplicate query (`Laptops portátiles para uso escolar` then
  `Laptops portátil para uso escolar`) → `cache_hit="hit"`, trace file shows
  `cache hit=true kind=semantic similarity=0.9664`.
- Two live-only defects were found and fixed on the way: (1) the RediSearch
  TAG query `@bucket:{classify-v1:none}` is a syntax error because `-` and `:`
  are operators — the tag is now `bucket_tag()` (hex SHA-256 of the bucket, on
  both `HSET` and `FT.SEARCH`); (2) redis-py 8 returns the RESP3 **dict** reply
  shape (`total_results` / `results[].extra_attributes`), not the legacy list —
  `_parse_search_reply` now handles both. Both are pinned by unit tests
  (`test_bucket_tag_is_a_redisearch_safe_token_for_real_buckets`,
  `test_store_semantic_writes_the_safe_bucket_tag_not_the_raw_bucket`,
  `test_semantic_hit_parses_the_resp3_dict_reply_shape`,
  `test_semantic_dict_reply_with_zero_results_is_a_miss`). The Redis index
  `paca_cache_semantic` exists and `FT.INFO` shows the HNSW FLOAT32 dim 1536 index.

Not verified: TTL expiry wall-clock (configured `CACHE_TTL_SECONDS=86400`;
not waited out).

## Follow-ups

- Consider flushing stale semantic entries written before the `bucket_tag` fix
  (they carry the raw bucket string and are never matched again).
