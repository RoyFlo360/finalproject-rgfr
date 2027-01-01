# Retrieval rules

What retrieval, fusion, reranking and the rate path **must** do. Descriptive
reference: `docs/retrieval.md`, `docs/classification.md`.

## 1. Hybrid search

- Retrieval is hybrid: vector search over `chunks.embedding` plus lexical
  search over `chunks.content_tsv`, fused by reciprocal rank fusion.
- Vector SQL uses cosine distance `<=>`, restricts to `embedding IS NOT NULL`
  and to the active snapshot's chunks, and sets `hnsw.ef_search` per query
  from `HNSW_EF_SEARCH` via `SET LOCAL`.
- Lexical SQL is OR over the query's Spanish lexemes
  (`to_tsvector('spanish', :q)` → `tsvector_to_array` → joined with ` | ` →
  `to_tsquery('spanish', ...)`) and ranks with `ts_rank_cd`. Do not use
  `websearch_to_tsquery`: it ANDs every term and natural-language queries matched
  nothing.
- Query parameters are always bound (no SQL string interpolation of user text).
- A searcher or database failure raises `RetrievalUnavailableError` (mapped to
  503); it is never swallowed into an empty result.

## 2. RRF (k=60)

- Fusion is reciprocal rank fusion: each list is ranked from 1; a chunk's
  score is the sum of `1 / (k + rank)` over the lists it appears in; `k`
  defaults to 60 and comes from `RRF_K`.
- Deduplicate by `chunk_id`, keep the best metadata occurrence, replace the
  chunk's `score` with the fused score, sort descending with a `chunk_id`
  tie-break.
- RRF is rank-based: no score normalization before fusion.
- The RRF function is pure and tested with known lists, ties and `k`
  boundaries.

## 3. Search shape

- Variants: the query plus the reformulation variants, deduplicated in order.
- Each variant is embedded once; for each variant a vector search and a
  lexical search run with `limit = top_k*4`.
- Fuse all lists; rerank the top `top_k*3` to `top_k` when reranking is on;
  otherwise keep the fused order and cut to `top_k` (`RETRIEVAL_TOP_K`,
  default 8).
- Empty results are a valid outcome (`candidates=[]`), never an error; the
  caller turns them into `status="no_evidence"` (abstain).
- `RetrievalResult` carries `candidates`, `stages_ms` (at least `retrieve`, and
  `rerank` when run), `query_variants` and `used_rate_filter`.

## 4. No rate embedding; the rate filter path

- Rates are never embedded and never appear in chunk text (`rules/chunking.md`).
- A rate question or a caller-supplied `rate_filter` uses the structured JSONB
  filter path instead of semantic search: `searcher.rate_filter(...)` returns
  candidates, `used_rate_filter=true`, and **no embedding call is made**.
- The filter maps to metadata keys exactly: `metadata->>'igi_kind'`,
  `metadata->>'ige_kind'`, `(metadata->>'igi_value')::float` for `igi_min`
  (`>=`) and `igi_max` (`<=`); bounds are 0–100 (`RateFilter`).
- The rate filter path is restricted to the active snapshot's chunks.
- Reranking does not apply on the rate filter path.

## 5. Reranking is optional

- `RERANK_ENABLED` defaults to `true` (spec 019); a no-op reranker keeps the fused
  order when the flag is off or the optional `sentence_transformers` import fails
  (`reranker_unavailable` warning). Install it with the optional `rerank`
  dependency group (`uv sync --group rerank`, spec 026).
- `rerank_score` must be on the 0..1 rubric scale: the mmarco cross-encoder
  returns raw logits, so the adapter maps them with `_sigmoid` before storing the
  score (spec 026); never clamp a raw logit directly.
- The cross-encoder (`RERANK_MODEL`, default
  `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`) is lazy-imported inside the
  adapter. An import failure yields the no-op reranker, never an import-time
  error.
- Tests use the no-op or `FakeReranker`; no hermetic test imports a real
  model or `torch`.
- At API startup, when `RERANK_ENABLED` and not `LLM_FAKE`, the model is prefetched
  in a background thread (spec 027) into `HF_HOME` so the first request does not
  pay the download; a prefetch failure logs `reranker_prefetch_failed` and the
  fused order stays in use. `GET /v1/rerank/status` is the only way the UI learns
  the state (`disabled`/`pending`/`downloading`/`ready`/`unavailable`).

## 6. Degradation

| Condition | Required behaviour |
| --- | --- |
| Searcher raises | `RetrievalUnavailableError` → 503 `dependency_unavailable` |
| Embedder fails on query embed | `EmbedderError` → 503 `dependency_unavailable` |
| Empty result | `candidates=[]` → `no_evidence`, `abstained=true` |
| Reranker disabled or unavailable | fused order preserved |
| Redis unavailable | retrieval runs uncached; warning, not error |

## 7. Boundaries

- Retrieval imports `corpus` only through its public ports (`Embedder`,
  `ChunkStore`/`CorpusReader`); it never imports `corpus` adapters, models or
  the ingestion service. Classification imports retrieval through
  `retrieval` public ports (`ChunkSearcher`, `Reranker`, `ScoredChunk`,
  `RetrievalResult`), never its adapters. A maintainability test asserts it.
- The `Embedder` port comes from the corpus module; retrieval does not
  instantiate a provider client directly.

## 8. Settings

`RETRIEVAL_TOP_K` 8, `RRF_K` 60, `RERANK_ENABLED` true, `RERANK_MODEL`
`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, `HNSW_EF_SEARCH` 40,
`EMBEDDING_DIMENSIONS` 1536. A change to a default is a spec change and
updates `docs/operations.md`, `.env.example` and `README.md`.

## 9. Tests required

- Unit: RRF math (known lists, ties, `k`), variant dedupe, `top_k` bounds.
- Integration with fakes: vector and lexical fused; the rate filter path
  bypasses semantic search and stores; rerank disabled keeps order; empty
  yields `[]`; searcher failure raises.
- Postgres (`postgres` marker): vector order by cosine, Spanish lexical match,
  metadata filter, rate filter.
- Performance: bounded call counts with deterministic fakes.
