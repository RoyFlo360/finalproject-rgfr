# 003 — Retrieval: hybrid vector + lexical, RRF, rerank, rate filter (M6)

- **Status:** Implemented
- **Date:** 2026-12-24
- **Scope:** `src/customs_rag/retrieval/**`, `tests/` (retrieval)
- **Supersedes / Superseded by:** —

## Problem

Given a normalized query (and optional variants) the system must return ranked
evidence chunks from the Postgres corpus with per-signal scores, and support a
structured rate/validity filter path for rate questions.

## Design

Ports (`retrieval/ports.py`):
```python
class ChunkSearcher(Protocol):
    def vector_search(self, embedding: list[float], *, limit: int, filters: dict | None = None) -> list[ScoredChunk]: ...
    def lexical_search(self, query: str, *, limit: int, filters: dict | None = None) -> list[ScoredChunk]: ...
    def rate_filter(self, *, igi_kind: str | None = None, ige_kind: str | None = None,
                    igi_max: float | None = None, igi_min: float | None = None,
                    limit: int = 20) -> list[ScoredChunk]: ...

class Reranker(Protocol):
    name: str
    def rerank(self, query: str, chunks: list[ScoredChunk], top_k: int) -> list[ScoredChunk]: ...
```
`ScoredChunk`: `chunk_id, document_id, text, metadata: dict, score: float,
vector_score: float | None, lexical_score: float | None, rerank_score: float | None`.

- Vector SQL: `SELECT ..., 1 - (embedding <=> %s::vector) AS score FROM chunks WHERE embedding IS NOT NULL [AND metadata @> %s] ORDER BY embedding <=> %s::vector LIMIT %s` with `SET LOCAL hnsw.ef_search = 40`.
- Lexical SQL: `websearch_to_tsquery('spanish', %s)` against `content_tsv`, `ts_rank_cd` score.
- RRF (`retrieval/fusion.py`): `rrf_fuse(lists, k=60)` — score = Σ 1/(k+rank), rank 1-based.
- Rerank: `CrossEncoderReranker` lazy-imports `sentence_transformers`; when
  `RERANK_ENABLED=false` or import fails, `NoopReranker` returns input order.
  `FakeReranker` deterministic by chunk order for tests.
- `RetrievalService.search(query, *, variants=None, top_k=None, rate_filter=None)
  -> RetrievalResult(candidates, stages_ms, query_variants, used_rate_filter)`:
  embed each query variant (deduped), vector+lexical per variant, RRF over all
  lists, take top `top_k*3`, rerank to `top_k` if enabled. If `rate_filter` is
  set, call `rate_filter` path and return those as candidates (no semantic
  search), `used_rate_filter=True`.
- Settings: `RETRIEVAL_TOP_K=8`, `RRF_K=60`, `RERANK_ENABLED=false`.
- Degradation: searcher raises → `RetrievalUnavailableError` (domain exception,
  mapped to 503 in routers). Empty result → empty candidates (caller abstains).

## Contract

```python
RetrievalService(searcher: ChunkSearcher, embedder: Embedder, reranker: Reranker, settings: Settings)
result = service.search("leche en polvo descremada", variants=["leche en polvo"])
# RetrievalResult(candidates=[ScoredChunk(...)], stages_ms={"retrieve": 12.0}, used_rate_filter=False)
```

## Tests

- Unit: RRF math (known lists, ties, k), dedupe of variants, top_k bounds.
- Integration (fake searcher): vector+lexical fused; rate_filter path bypasses
  semantic; rerank disabled keeps order; empty → [].
- Postgres (`@postgres`): vector search orders by cosine; lexical matches
  Spanish text; metadata filter works.
- Maintainability: retrieval imports only `corpus` public ports, not internals.

### Test doubles (pinned names)

`src/customs_rag/retrieval/fakes.py`: `FakeSearcher(vector_hits=None,
lexical_hits=None, rate_hits=None)` returning scripted `ScoredChunk` lists and
recording call args; `FakeReranker(reverse=False)` deterministic.
`NoopReranker` lives in `retrieval/rerank.py`.

### Composition root (pinned)

`retrieval/service.py`: `RetrievalService(searcher: ChunkSearcher, embedder: Embedder,
reranker: Reranker, settings: Settings)`; `.search(query: str, *, variants: list[str] | None = None,
 top_k: int | None = None, rate_filter: RateFilter | None = None) -> RetrievalResult`.
`retrieval/fusion.py`: `rrf_fuse(lists: list[list[ScoredChunk]], k: int = 60) -> list[ScoredChunk]`.
`retrieval/adapters/postgres_searcher.py`: `PostgresChunkSearcher(engine: Engine, settings: Settings)`.
`retrieval/rerank.py`: `CrossEncoderReranker(model_name)`, `NoopReranker`, `build_reranker(settings)`.

## Verification

Verified on 2026-12-24 (commit `62c205b`): Python 3.14.3, uv 0.12.10, local
Postgres 16.2 + pgvector 0.6.2 at `127.0.0.1:55432`.

| Command | Result |
| --- | --- |
| `uv run ruff check .` | All checks passed! |
| `uv run pytest -q` | 498 passed, 7 skipped (opt-in only) |
| `TEST_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:55432/customs_test uv run pytest -q -m postgres` | 5 passed |
| `uv run pytest -q -m smoke` | 8 passed |
| `uv run python scripts/e2e_no_llm.py` | 22 checks passed, 0 failed |

E2E without chat-LLM calls (`FakeLLMClient`, real OpenAI query embeddings, real
Postgres corpus): `04021001` / `0402100100` returned as top-1 with confidence
0.7201 (`medium`), citations carried provenance, the rate-filter path returned
candidates without embedding, and an off-topic query returned 422 `out_of_scope`
with zero LLM calls.

Deviation fixed after the real-corpus run: lexical search is the OR of the
Spanish lexemes (`tsvector_to_array` + ` || ' | '` → `to_tsquery`),
ranked with `ts_rank_cd`; `websearch_to_tsquery` ANDed every term and returned
zero hits for natural-language queries.

Not verified: a GitHub Actions run; live chat-LLM provider calls (user runs
them via the UI).

## Follow-ups

- Tune `ef_search` and top_k with evals (spec 008).
