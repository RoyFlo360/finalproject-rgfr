# 004 — Classification: scope gate, query processing, grounded generation, confidence, citations, guardrails, API (M7–M8)

- **Status:** Implemented
- **Date:** 2026-12-24
- **Scope:** `src/customs_rag/classification/**`, `src/customs_rag/api/routers/classify.py`, `src/customs_rag/api/errors.py`, `tests/` (classification, api)
- **Supersedes / Superseded by:** —

## Problem

`POST /v1/classify` must turn a natural-language product description into the
§4.11 answer contract: scope verdict, reformulation, retrieval, grounded
answer with justification steps and citations, deterministic confidence,
abstention, guardrails — with zero provider calls for short or off-topic
queries.

## Contract

```
POST /v1/classify
{"query": "leche en polvo descremada para importar a México",
 "idempotency_key": null,
 "rate_filter": null}            # {"igi_kind"?: ..., "ige_kind"?: ..., "igi_min"?: ..., "igi_max"?: ...}
→ 200 ClassificationResponse (plan §4.11)
→ 422 {"error": {"code": "query_too_short", "message": "...", "min_chars": 10}}
→ 422 {"error": {"code": "out_of_scope", "message": "Solo se aceptan consultas de clasificación de mercancías. Describe el producto que quieres clasificar."}}
→ 503 {"error": {"code": "dependency_unavailable", "message": "..."}}
→ 422 {"error": {"code": "validation_error", "message": "...", "details": [...]}}
```

### Schemas (`classification/schemas.py`)

- `ClassificationRequest(query: str = Field(min_length=10, max_length=2000),
  idempotency_key: str | None = None, rate_filter: RateFilter | None = None)`
  `extra="forbid"`. `RateFilter(igi_kind, ige_kind, igi_min, igi_max)`.
- `ClassificationResponse` with the §4.11 fields: `request_id, trace_id,
  status ("answered"|"abstained"|"no_evidence"), abstained,
  query: QueryInfo | None, result: ResultInfo | None,
  candidates: list[Candidate], justification: Justification | None,
  citations: list[Citation], confidence: ConfidenceInfo | None,
  missing_evidence: list[MissingEvidence], related_requirements,
  guardrails: Guardrails, review: ReviewInfo, generation: GenerationInfo,
  trace: TraceInfo, error: ErrorBody | None`.
- `QueryInfo(text, normalized_terms, reformulated, reformulation_model,
  variants, extracted: ExtractedQuery, source ("llm"|"fallback"), confidence)`.
- `ExtractedQuery(product_terms, material, use, presentation, brand_or_model,
  origin_country, destination_regime, hinted_codes, rate_question,
  missing_facets)`.
- `ConfidenceInfo(score, band ("high"|"medium"|"low"|"insufficient"), threshold,
  components {retrieval_similarity, rerank_score, candidate_agreement,
  evidence_coverage}, rationale)`.
- `ResultInfo(code, formatted_code, level, description, name, path[PathStep],
  rates {igi{text,kind,value}, ige{text,kind,value}, unit,
  rate_effective_from, rate_effective_to, validity_basis}, dataset_version,
  ligie_version)`.
- `Citation(citation_id, chunk_id, kind, label, code, level, record_id,
  record_hash, dataset_version, source_document_id, source_authority,
  source_title, source_url, source_sha256, page, section)`.

### Scope gate (`classification/scope_gate.py`) — plan §4.14

Pure deterministic screen:
```python
@dataclass(frozen=True) class ScreenResult: customs_signal: bool; product_grounding: bool; off_topic_intent: bool
def screen(query: str, lexicon: frozenset[str]) -> ScreenResult
```
- `customs_signal`: tariff-code regex `\b\d{4}\.\d{2}\.\d{2}\b` or
  `\b\d{8,10}\b`; trade vocabulary (importar, exportar, aduana, fracción,
  partida, arancel, NOM, IGI, IGE, LIGIE, clasificar, TIGIE, NICO, mercado
  exterior, aduanal); rate intent (exento, %, prohibida, vigencia, cuota).
- `product_grounding`: ≥1 content token (len ≥ 4, non stopword, folded
  accent-insensitive) in the lexicon.
- `off_topic_intent`: versioned ES/EN pattern list `OFF_TOPIC_PATTERNS`:
  receta/cómo hacer/cómo preparar/ingredientes/hornear/cocinar; mejor
  restaurante/dónde comer/qué me recomiendas; chit-chat/trivia (hola, qué tal,
  cuéntame un chiste, quién eres); homework/tarea; coding (código, python,
  javascript, función); weather/clima; noticias/news; traducción/translate.
Decision table exactly as plan §4.14 (5 rows). `customs_signal` → in_scope;
`!customs && grounding && !off` → in_scope; `!customs && grounding && off` →
classifier; `!customs && !grounding && !off` → classifier; `!customs &&
!grounding && off` → out_of_scope, 0 calls.
Classifier: `llm.call_structured(prompt scope_gate v1, ScopeVerdict(in_scope: bool,
reason_code: str))` bounded by `SCOPE_GATE_MAX_TOKENS` (default 256), temperature 0,
timeout `SCOPE_GATE_TIMEOUT_SECONDS` (default 10.0 s), one retry on
transport error, cache by sha256(normalized_query + prompt_version). Degradation:
classifier error/timeout or `SCOPE_GATE_CLASSIFIER_ENABLED=false` → grounding ?
in_scope : out_of_scope, `via="degraded"`. `SCOPE_GATE_ENABLED=false` → in_scope.
(The original `≤16 tokens / 2 s` budget was superseded by spec 009: it truncated
the classifier JSON and made the gate degrade to `out_of_scope` for brand-only
product queries.)

Returns `GateDecision(in_scope, reason_code, via ("deterministic"|"classifier"|"degraded"|"disabled"), llm_calls, cached)`.

### Query processing (`classification/query_processing.py`)

Order: `normalize` (strip invisible chars U+200B–U+200F, U+FEFF, collapse
whitespace, strip) → visible length `< 10` → `QueryTooShortError(min_chars=10)`
→ scope gate → rate-intent detection → structured extraction + reformulation
(LLM structured: `ReformulationResult(search_query, variants[1..3],
extracted: ExtractedQuery, confidence)`) → fallback on LLM error: cleaned text
as search_query, `source="fallback"`, confidence min(0.5, ...) . hinted_codes
matched by regex `\d{4}\.\d{2}\.\d{2}` → digits, validated against corpus codes.
`normalize_query(text) -> str`, `visible_length(text) -> int` in
`shared/text.py`.

### Generation (`classification/service.py`)

```python
class ClassificationService:
    def __init__(self, retrieval, llm, settings, *, lexicon_provider, store_repo/...): ...
    def classify(self, req: ClassificationRequest, *, request_id: str, trace_id: str) -> ClassificationResponse
```
Flow: normalize → length → scope gate → (out_of_scope → raise OutOfScopeError)
→ reformulate → retrieve → if empty → `status="no_evidence"`, abstained true →
else generate structured `GroundedAnswer(summary, steps[Step(step, claim,
evidence_chunk_ids, rule_id)], chosen_chunk_id, missing_evidence[])` → output
guard: validate schema, keep only steps whose evidence ids exist in retrieved
chunks (uncited removed, counted), map citation ids → Citations from chunks →
confidence rubric → threshold → abstain (`status="abstained"`, result null) when
score < `ABSTENTION_THRESHOLD` or no chosen chunk.

### Confidence rubric (`classification/confidence.py`) — deterministic

```python
def compute_confidence(*, retrieval_similarity: float, rerank_score: float,
    candidate_agreement: float, evidence_coverage: float, threshold: float) -> ConfidenceInfo
score = 0.40*retrieval_similarity + 0.30*rerank_score + 0.15*candidate_agreement + 0.15*evidence_coverage
```
Bands: `score >= 0.75` high; `0.50 <= score < 0.75` medium; `< 0.50` low;
abstained → insufficient. `candidate_agreement` = 1 - (top1 - top2)/top1 when
≥2 candidates else 0.5. `evidence_coverage` = cited/required (1.0 when every
step cites an existing chunk). `retrieval_similarity` = mean fused-normalized
score of top-k clipped 0..1 (vector cosine clipped, or 1/(rank)). LLM
self-report is advisory only (never in the score).

### LLM port (`classification/ports.py`)

```python
class LLMClient(Protocol):
    def call_structured(self, *, system: str, user: str, schema: dict,
                        schema_name: str, max_tokens: int, temperature: float = 0.0,
                        timeout: float | None = None) -> LLMResult: ...
# LLMResult(content: dict, model: str, tokens_in: int, tokens_out: int, cost_usd: float,
#           fallback_used: bool, latency_ms: float, cache_hit: bool)
```
- `LiteLLMClient` adapter: `litellm.completion(model=primary, messages, response_format={"type":"json_schema","json_schema":{"name":..., "schema":..., "strict": True}}, temperature, max_tokens, timeout)`; on failure/exception → fallback model once; cost from settings prices rounded 6dp; never logs payload.
- `FakeLLMClient`: deterministic; inspects `schema_name`:
  - `scope_gate` → `{"in_scope": <true if grounding-like else False>, "reason_code": "product_classification"}` (scriptable override).
  - `query_reformulation` → search_query = query, variants [query], extracted from query tokens, confidence 0.8.
  - `classification` → picks first evidence chunk id; summary/steps citing the provided chunk ids; deterministic.
  - Scriptable: `FakeLLMClient(script={...})`; counts `calls`, `scope_calls`, `reformulate_calls`, `classify_calls`; raises `LLMUnavailableError` when configured.
- Selection: `LLM_FAKE=true` → FakeLLMClient (e2e without provider calls); otherwise LiteLLMClient requires a key (`DEEPSEEK_API_KEY` or `OPENAI_API_KEY`) else raises at call time (503).

### Guardrails (`classification/guardrails.py`)

- Input: length (10..2000), scope gate, prompt-injection patterns
  (`ignora las reglas`, `ignore previous`, `system prompt`, `jailbreak`) →
  still allowed through scope gate verdict; instruction text is not treated as
  authority.
- Retrieval: min evidence (≥1 chunk) else `no_evidence`.
- Output: schema validation; citation coverage (every step cites existing
  chunk); unsupported claims removed and counted; `guardrails = {input:
  "pass"|"blocked", retrieval: "pass"|"empty", output: "pass"|"repaired",
  citation_coverage, unsupported_claims_removed}`.

### Errors (`shared/exceptions.py` + `api/errors.py`)

Domain exceptions: `QueryTooShortError(min_chars)`, `OutOfScopeError(reason_code)`,
`DependencyUnavailableError`, `LLMUnavailableError`, `NotFoundError`.
Mapped in `api/errors.py` handlers registered in `create_app()` to the status
codes above with `{"error": {"code", "message", ...}}`.

### Request pipeline and idempotency

- `request_id = "req_" + 16 hex`, `trace_id = "tr_" + 16 hex` (or reuse
  middleware state). Response `request_id`/`trace_id` equal the headers.
- Idempotency: key = sha256(idempotency_key + "\x00" + normalized_query);
  store in-process OrderedDict bounded 256 (Redis optional); on hit return the
  stored response unchanged without provider calls.
- Trace: `trace_events` row per stage via `observability` (`TraceSink` port;
  Postgres sink + no-op). `GET /v1/trace/{trace_id}` returns them.
- Never log query text: log `chars`, `query_hash`, counts, model, tokens.

## Tests

- Unit: scope-gate decision table (one test per row), false-positive corpus
  ≥30 real product queries incl. food, off-topic corpus ≥20, injection strings;
  BVA length 9/10/11; normalization (zero-width, whitespace); confidence bands
  boundaries 0.49/0.50/0.74/0.75; rubric formula; output guard strips uncited;
  guardrail decisions; `RateFilter` bounds.
- Integration: `/v1/classify` with FakeLLM + fake retrieval — answered contract
  shape (all §4.11 keys), abstained, no_evidence, 422 query_too_short (10-char
  boundary and `min_chars: 10`), 422 out_of_scope with `llm_calls == 0`, 422
  validation, 503 dependency unavailable; idempotency replay; correlation ids
  mirrored in body.
- Contract: OpenAPI has `/v1/classify`; `response_model` declared; `extra="forbid"`.
- Security: SQL injection payloads in query; prompt-injection strings do not
  bypass the gate; no stack/secret in error bodies.
- Performance: call counts (deterministic refusal 0 LLM calls; ambiguous 1
  scope call; answered ≤ 2 LLM calls + embeddings).

### Test doubles and composition root (pinned)

`classification/fakes.py`: `FakeLLMClient(script: dict[str, dict] | None = None,
raise_on: set[str] | None = None)` with counters `calls`, `scope_calls`,
`reformulate_calls`, `classify_calls`, `last_prompts: list[tuple[str, str]]`;
`FakeClassificationRepository` (in-memory conversations/messages/reviews/request_log).

`classification/scope_gate.py`: `ScreenResult(customs_signal, product_grounding,
off_topic_intent)`, `screen(query: str, lexicon: frozenset[str]) -> ScreenResult`,
`ScopeGate(llm: LLMClient | None, settings: Settings).evaluate(query: str, lexicon: frozenset[str]) -> GateDecision`,
`OFF_TOPIC_PATTERNS` (versioned tuple of regexes), `TRADE_VOCABULARY`, `RATE_INTENT_PATTERNS`.
`classification/confidence.py`: `compute_confidence(*, retrieval_similarity, rerank_score,
 candidate_agreement, evidence_coverage, threshold, abstained=False) -> ConfidenceInfo`.
`classification/query_processing.py`: `process_query(query, *, scope_gate, llm, settings,
 lexicon) -> QueryProcessingResult` (raises `QueryTooShortError`, `OutOfScopeError`).
`classification/service.py`: `ClassificationService(retrieval, llm, settings, *, lexicon_provider, trace_sink=None)`
with `.classify(req: ClassificationRequest, *, request_id: str, trace_id: str) -> ClassificationResponse`.
`classification/llm_adapters.py`: `LiteLLMClient(settings)`; `classification/guardrails.py`.
`classification/models.py` (Base) and `classification/repository.py`: `PostgresClassificationRepository(engine)`.
`config.py`: `FakeLLMClient` is selected by `LLM_FAKE=true`; settings are built in
`api/main.py` via `shared/dependencies.py`.

## Verification

Verified on 2026-12-24 (commit `62c205b`): Python 3.14.3, uv 0.12.10, local
Postgres 16.2 + pgvector 0.6.2 at `127.0.0.1:55432`.

| Command | Result |
| --- | --- |
| `uv run ruff check .` | All checks passed! |
| `uv run pytest -q` | 498 passed, 7 skipped (opt-in only: 4 `@postgres` in `tests/integration/test_migrations_0002.py`, 1 `@postgres` in `tests/integration/test_postgres_store.py`, 2 `@ui`) |
| `TEST_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:55432/customs_test uv run pytest -q -m postgres` | 5 passed |
| `uv run pytest -q -m smoke` | 8 passed |
| `uv run python scripts/check_contract.py` | OK: all 11 UI-consumed routes are declared in the OpenAPI schema. |
| `uv run python scripts/e2e_no_llm.py` | 22 checks passed, 0 failed |

E2E without chat-LLM calls (`FakeLLMClient`, real OpenAI query embeddings, real
Postgres corpus): `/v1/classify` returned `04021001` / `0402100100` as top-1
with confidence 0.7201 (`medium`), justification steps cited `citation_ids`
with provenance, off-topic queries returned 422 `out_of_scope` with 0 LLM
calls, short queries returned 422, the `rate_filter` path returned candidates,
trace events were persisted, and review/request-log lookup worked.

Deviations from the design above, fixed after the real-corpus run:

- Confidence components use the best candidate, not averages over top-k:
  `retrieval_similarity` is the max best-candidate vector similarity clamped
  0..1; `rerank_score` is the top rerank score when present, otherwise that
  similarity; `candidate_agreement` is computed from the sorted vector scores
  of the top-2 candidates. Averaging over top-k dragged a correct top-1 hit
  (cosine 0.60) to 0.48 and abstained. Weights and bands are unchanged; see
  `docs/classification.md`.
- Lexical retrieval used by step 8 is OR over the Spanish lexemes with
  `ts_rank_cd` (`docs/retrieval.md`); `websearch_to_tsquery` ANDed every term
  and returned zero hits for natural-language queries.
- Service factories in `src/customs_rag/shared/dependencies.py` are process
  singletons so the idempotency cache and the scope-classifier cache persist
  across requests.
- `GET /v1/trace/{trace_id}` reads `trace_events` directly, so refused
  requests (no `request_log` row) remain traceable.
- Product nouns were removed from the deterministic chit-chat patterns so
  off-topic chit-chat does not swallow product queries.
- Unhandled errors are logged with the exception type only (no message text).

Not verified: a GitHub Actions run; live chat-LLM provider calls (the user
runs those via the UI).

## Follow-ups

- Live-LLM conformance tests behind `RAG_LIVE_LLM=1` (manual, user runs via UI).
