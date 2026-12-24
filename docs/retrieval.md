# Retrieval

How the system turns a normalized query (and optional reformulation variants)
into ranked evidence chunks from the Postgres corpus. Everything here is
PLANNED — not yet implemented; the port contract is implemented in
`src/customs_rag/retrieval/ports.py`.

## Contract

Ports (`src/customs_rag/retrieval/ports.py`):

```python
class ChunkSearcher(Protocol):
    def vector_search(self, embedding: list[float], *, limit: int, filters: dict | None = None) -> list[ScoredChunk]: ...
    def lexical_search(self, query: str, *, limit: int, filters: dict | None = None) -> list[ScoredChunk]: ...
    def rate_filter(self, *, igi_kind=None, ige_kind=None, igi_min=None, igi_max=None, limit: int = 20) -> list[ScoredChunk]: ...

class Reranker(Protocol):
    name: str
    def rerank(self, query: str, chunks: list[ScoredChunk], top_k: int) -> list[ScoredChunk]: ...
```

`ScoredChunk` (dataclass, implemented):

`chunk_id`, `document_id`, `text`, `metadata: dict`, `score: float`,
`vector_score: float | None`, `lexical_score: float | None`,
`rerank_score: float | None`.

`RetrievalResult` (dataclass, implemented):

`candidates: list[ScoredChunk]`, `stages_ms: dict[str, float]`,
`query_variants: list[str]`, `used_rate_filter: bool`.

`RetrievalService.search(query, *, variants=None, top_k=None, rate_filter=None)`
returns a `RetrievalResult`.

## Normal (semantic) path

1. `variants = [query] + variants`, deduplicated in order.
2. Embed every distinct variant through the `Embedder` port.
3. For each variant, call `vector_search(limit=top_k*4)` and
   `lexical_search(limit=top_k*4)`.
4. Fuse all result lists with reciprocal rank fusion, k from `RRF_K` (60).
5. Take the top `top_k*3` fused candidates and rerank to `top_k` when the
   reranker is active; otherwise keep order and cut to `top_k`.
6. `stages_ms` records `retrieve` and `rerank` durations. Empty results yield
   `candidates=[]` and the caller abstains with `no_evidence`.

`top_k` defaults to `RETRIEVAL_TOP_K` (8).

### Vector search SQL semantics

```sql
SELECT ..., 1 - (embedding <=> %s::vector) AS score
FROM chunks
WHERE embedding IS NOT NULL
  AND metadata->>'snapshot_id' = :active_snapshot_id
  [AND metadata @> %s]
ORDER BY embedding <=> %s::vector
LIMIT %s
```

- Operator `<=>` is cosine distance; `1 - distance` is cosine similarity.
- `SET LOCAL hnsw.ef_search = :ef_search` runs in the same transaction, from
  `HNSW_EF_SEARCH` (default 40).
- The HNSW index is `vector_cosine_ops` with `m=16`, `ef_construction=128`.
- Only chunks of the active snapshot are searched (`snapshot_id` from metadata).

### Lexical search SQL semantics

```sql
SELECT ..., ts_rank_cd(content_tsv, q) AS score
FROM chunks, websearch_to_tsquery('spanish', %s) q
WHERE content_tsv @@ q
  [AND metadata @> %s]
ORDER BY score DESC
LIMIT %s
```

- `content_tsv` is a generated column:
  `to_tsvector('spanish', coalesce(text,''))`, GIN-indexed.
- `websearch_to_tsquery('spanish', ...)` handles user text safely (no SQL or
  tsquery operator injection).

## Reciprocal rank fusion

`rrf_fuse(lists, k=60)`:

- Each list is ranked from 1.
- Score of a chunk = sum over lists of `1 / (k + rank)` for its position in
  that list.
- Chunks are deduplicated by `chunk_id`; metadata from the best occurrence is
  kept, `score` is replaced by the fused score.
- Results are sorted by fused score descending, tie-broken by `chunk_id`
  ascending.

RRF is rank-based, so vector cosine and lexical `ts_rank_cd` scores need no
normalization before fusion.

## Optional reranking

- `RERANK_ENABLED` defaults to `false`. The default cross-encoder model is
  `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`.
- The cross-encoder is lazy-imported inside the adapter (`sentence_transformers`).
  When the flag is off, or the import fails, a no-op reranker returns the input
  order unchanged.
- `FakeReranker` (deterministic by chunk order) is the default test double;
  tests never import a real model.

## Rate filter path

Questions about rates ("qué fracciones están exentas", "cuáles tienen IGI
5%") bypass semantic search. When a `rate_filter` is supplied (by the caller via
`rate_filter` on the request, or by rate-intent detection):

1. The service calls `searcher.rate_filter(igi_kind, ige_kind, igi_min,
   igi_max, limit)`.
2. No embedding is made and no semantic search runs.
3. The returned chunks are the candidates; `used_rate_filter=true`.
4. Reranking does not apply on this path (the order is the filter's).

The filter reads chunk metadata:

| Parameter | JSONB field | Comparison |
| --- | --- | --- |
| `igi_kind` | `metadata->>'igi_kind'` | equality |
| `ige_kind` | `metadata->>'ige_kind'` | equality |
| `igi_min` | `(metadata->>'igi_value')::float` | `>=` |
| `igi_max` | `(metadata->>'igi_value')::float` | `<=` |

`igi_min` and `igi_max` are bounded 0–100 in `RateFilter`. Only the active
snapshot's chunks are scanned. Rates are never embedded — this path is the only
way rate questions are answered from the corpus.

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| `RETRIEVAL_TOP_K` | `8` | final candidate count |
| `RRF_K` | `60` | RRF constant |
| `RERANK_ENABLED` | `false` | enable the cross-encoder |
| `RERANK_MODEL` | `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` | reranker model name |
| `HNSW_EF_SEARCH` | `40` | HNSW search effort per query |
| `EMBEDDING_DIMENSIONS` | `1536` | query embedding dimension |

## Degradation

| Condition | Behaviour |
| --- | --- |
| Searcher raises (DB or index failure) | raised as `RetrievalUnavailableError`; routers map it to 503 `dependency_unavailable` |
| Embedder fails during query embedding | `EmbedderError`; routers map it to 503 |
| Empty result | `candidates=[]`; the caller returns `status="no_evidence"` |
| Reranker unavailable (flag off or import error) | no-op reranker keeps fused order |
| Redis cache unavailable | retrieval runs uncached; warning logged |

## Test doubles

- `FakeSearcher(vector_hits, lexical_hits, rate_hits)` returns scripted
  `ScoredChunk` lists and records call arguments.
- `FakeReranker(reverse=False)` deterministic.
- No-op reranker is the default in hermetic tests.

## What exists today

PLANNED — not yet implemented: the retrieval service, RRF fusion, rerank
factory, Postgres searcher adapter and fakes. Implemented: the port and data
contracts in `src/customs_rag/retrieval/ports.py`.
