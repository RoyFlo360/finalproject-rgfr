# API rules

What a route, status code, error body or response schema **must** satisfy.
Descriptive reference: `docs/architecture.md`, `docs/data-flows.md`,
`docs/classification.md`.

## 1. Routes

The following routes are implemented and consume `response_model`s:

| Method | Path | Success | Error branches |
| --- | --- | --- | --- |
| GET | `/v1/health` | 200 `LivenessResponse` (`status`, `version`, `environment`) — liveness; touches no dependency | — |
| GET | `/v1/health/ready` | 200 `ReadinessResponse` (`status`, `checks`) — readiness; 503 when database or Redis is down; never an LLM call | 503 |
| POST | `/v1/classify` | 200 `ClassificationResponse` | 422 `query_too_short`, 422 `out_of_scope`, 422 `validation_error`, 503 `dependency_unavailable`, 503 `llm_unavailable`, 500 `internal_error` |
| POST | `/v1/ingest` | 201 `IngestReport` (multipart `files` + form `mode=replace\|append`) | 413 `file_too_large`, 422 `unsupported_file`, 422 `validation_error`, 503 `dependency_unavailable` |
| GET | `/v1/ingest/{id}` | 200 `IngestReport` (a `failed` run is still 200) | 404 `not_found` |
| GET | `/v1/ingest?limit=20` | 200 `{"runs": [IngestRunSummary]}` | 422 `validation_error` |
| GET | `/v1/snapshot` | 200 `SnapshotSummary` | 404 `not_found` when no active snapshot |
| GET | `/v1/chunks/{chunk_id}` | 200 `ChunkResponse` | 404 `not_found` |
| GET | `/v1/trace/{trace_id}` | 200 `TraceResponse` | 404 `not_found` |
| GET | `/v1/usage` | 200 `UsageTotalsResponse` (in-process ledger totals + `by_event`) | — |
| GET | `/v1/metrics` | 200 `MetricsResponse` (aggregate metrics from `trace_events`/`request_log` + usage) | — |
| GET | `/v1/rerank/status` | 200 `RerankerStatusResponse` (`enabled`, `model`, `state`, `progress`, `downloaded_bytes`, `total_bytes`, `detail`) | — |
| POST | `/v1/reviews/{request_id}` | 200 `ReviewRecord` | 404 `not_found`, 422 `validation_error` |
| POST | `/v1/conversations` | 201 `ConversationCreated` | 422 `validation_error` |
| GET | `/v1/conversations?days=7` | 200 `ConversationList` | 422 `validation_error` |
| GET | `/v1/conversations/{id}` | 200 `ConversationDetail` | 404 `not_found` |
| POST | `/v1/conversations/{id}/messages` | 200 `PostMessageResponse` | 404 `not_found`, 422 `query_too_short`, 422 `out_of_scope`, 422 `validation_error` |

Ingest is synchronous in v1: `POST /v1/ingest` returns the final
`IngestReport` with status 201 (the `queued` status string remains part of the
enum for future use).

## 2. Error body shape

Every error response is:

```json
{"error": {"code": "<code>", "message": "<fixed user message>", "...": "optional extra fields"}}
```

`ErrorBody` in `src/customs_rag/classification/schemas.py` carries `code`,
`message`, optional `min_chars`, optional `details`. Codes and statuses:

| Code | Status | When | Extra fields |
| --- | --- | --- | --- |
| `query_too_short` | 422 | normalized query has fewer than 10 visible characters | `min_chars: 10`; message `La consulta debe tener al menos 10 caracteres.` |
| `out_of_scope` | 422 | domain-scope gate refused the request | message `Solo se aceptan consultas de clasificación de mercancías. Describe el producto que quieres clasificar.` |
| `validation_error` | 422 | request schema violation (including unknown field) | `details` (sanitised; no input echo) |
| `not_found` | 404 | resource id unknown | — |
| `unsupported_file` | 422 | upload extension not allowed or filename not permitted | — |
| `file_too_large` | 413 | upload exceeds `INGEST_MAX_FILE_MB` | — |
| `dependency_unavailable` | 503 | database, searcher or embedder failure | — |
| `llm_unavailable` | 503 | primary and fallback LLM both failed when a call was required | — |
| `internal_error` | 500 | unhandled exception | — |

Rules:

- A response never carries a stack trace, provider body or secret. The
  user-facing message is fixed; the cause is logged as a structured error event
  with `request_id` and `trace_id`.
- Handlers live in a dedicated `api` error-handler module registered in
  `create_app()`; routers never build error bodies ad hoc.

## 3. Domain exceptions and their mapping

Services raise domain exceptions from `src/customs_rag/shared/exceptions.py`;
routers (through the registered handlers) map them:

| Exception | Status | Code |
| --- | --- | --- |
| `QueryTooShortError` | 422 | `query_too_short` |
| `OutOfScopeError` | 422 | `out_of_scope` |
| `NotFoundError` | 404 | `not_found` |
| `DependencyUnavailableError`, `RetrievalUnavailableError`, `EmbedderError` | 503 | `dependency_unavailable` |
| `LLMUnavailableError` | 503 | `llm_unavailable` |
| FastAPI `RequestValidationError` | 422 | `validation_error` |
| any unhandled `Exception` | 500 | `internal_error` |

A service **must not** raise `HTTPException`; a router translates and nothing
else. A service must not catch a domain exception to hide it.

## 4. Schemas

- Every route declares `response_model` naming the type it returns — never the
  request model; an error branch may also declare its `responses={503: ...}`.
- Request models with a fixed contract use `ConfigDict(extra="forbid")`.
  `ClassificationRequest`, `RateFilter`, `PostMessageRequest` and
  `ReviewRequest` do.
- Bounds live in both the schema (`min_length=10`, `max_length=2000`,
  `idempotency_key max_length=128`, `RateFilter` 0–100) and the service check
  (visible length after normalization), so API and UI cannot disagree.
- Models live beside the route or in the owning module's public `schemas.py`.
- `ClassificationResponse.chosen_candidate` is optional (default `None`): the
  candidate the generator chose, kept on `abstained` answers where `result` is
  null so the UI can show the model's pick instead of the retrieval rank-1
  (spec 025).
- A changed field name, bound, default or status code is a spec change (see
  `rules/documentation.md` §1) and must be reflected in the OpenAPI contract
  tests and in `docs/`.

## 5. Correlation and idempotency

- Every response carries `X-Request-Id` and `X-Trace-Id` (set by
  `CorrelationMiddleware` in `src/customs_rag/api/main.py`); the classification
  answer's `request_id` and `trace_id` fields equal those headers.
- `POST /v1/classify` and `POST /v1/conversations/{id}/messages` accept an
  optional `idempotency_key`. The store key is
  `sha256(idempotency_key + "\x00" + normalized_query)`; a hit returns the
  stored response unchanged with no provider call. The key is bounded to 128
  characters and the in-process store to `IDEMPOTENCY_CACHE_SIZE` entries.
- `POST /v1/classify` writes a `request_log` row (`request_id`, `trace_id`,
  `status`) so `POST /v1/reviews/{request_id}` can resolve it or 404.
- `GET /v1/trace/{trace_id}` reads `trace_events` directly (not `request_log`),
  so a refused request (422) remains traceable.

## 6. Refusals and persistence

- 422 refusals (`query_too_short`, `out_of_scope`, `validation_error`) are not
  persisted: no conversation message, no `request_log` row needed, no cost
  entry. `POST /v1/conversations/{id}/messages` writes nothing on a 422.
- A failed message store writes nothing (one transaction for user message,
  assistant message and `message_count`).

## 7. Health

- `GET /v1/health` touches no dependency. `GET /v1/health/ready` runs the
  injected probes with `PROBE_TIMEOUT_SECONDS` and returns 503 when one fails.
- Neither probe calls an LLM.

## 8. CORS

`CORSMiddleware` with the explicit allow-list from `CORS_ALLOWED_ORIGINS`
(never `*`), `allow_credentials=False`, methods `GET`/`POST`, headers
`content-type` and `idempotency-key`. No new route may require a method or
header outside that set without changing the allow-list in the same change.

## 9. Tests every change must satisfy

For a new or changed route: happy path, schema validation, every error branch
above (status and body shape), unknown field rejection, correlation ids echoed,
idempotency replay, no secret or stack in the body, and the OpenAPI presence of
the route. See `rules/testing.md` and `rules/qa.md`.
