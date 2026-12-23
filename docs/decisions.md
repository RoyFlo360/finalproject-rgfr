# Decisions

Index of specs and the decisions they record. Each row links the spec and states
its status. A superseded spec stays in the list.

| Spec | Title | Status |
| --- | --- | --- |
| — | No specs yet. First is the repository skeleton (M1). | — |

## Decision log (non-spec)

Small choices recorded before their spec exists. Each is folded into a spec when
the owning subsystem is specified.

- **2026-12-23** — Embedding model: OpenAI `text-embedding-3-small` (1536 dims,
  supports Spanish; user-confirmed).
- **2026-12-23** — Observability stack matches the legacy RAG project:
  structlog + Pydantic Logfire; error tracking to be selected.
- **2026-12-23** — Classification stance: the RAG is decision support for human
  review; the LLM is not the decider or approver (user-approved).
- **2026-12-23** — Chunking: all hierarchy levels (`hs2`..`nico10`).
- **2026-12-23** — `arancel-mx` code is copied into this repo and modified as
  needed, not added as a dependency.
- **2026-12-23** — Trace persistence: both Postgres `trace_events` and Logfire.
- **2026-12-23** — Testing: TDD + BDD with Gherkin, white/gray/black box,
  mocked LLM by default, live LLM behind a flag.
- **2026-12-23** — Architecture: modular monolith at the system level; hexagonal
  (ports & adapters) applied selectively inside the AI-facing modules (`corpus`,
  `retrieval`, `classification`). Modules: `corpus`, `retrieval`,
  `classification`, `observability`, `shared`, `api`, `ui`, `evals`. One-way
  dependencies; module internals are private; ports are core-owned Protocols
  with real adapters and test fakes. See `plan.md` §4.0.
- **2026-12-23** — Rates placement in chunks: **metadata only** (option B).
  Embedded text = path + description + unit; rates resolved from the record at
  answer time with validity dates; rate questions use a structured JSONB filter.
- **2026-12-23** — Corpus includes national notes (266), NOM requirements
  (3,305) and GIR / complementary rules extracted from
  `official-sources/ligie-consolidated.pdf` (verified pages 848–850).
- **2026-12-23** — Redis caching enabled (exact + semantic) with provider
  prompt caching as fallback layer; Redis off the critical path.
- **2026-12-23** — Reviewer decisions persisted in `review_decisions` and feed
  the golden set.
- **2026-12-23** — Query text redacted before Logfire export.
- **2026-12-23** — Spanish UI, English code and docs.
- **2026-12-23** — Ingestion in-process background task, auto-run on first
  Docker start, re-triggerable from UI/API; no queue worker for v1.
- **2026-12-23** — Planned answer contract in `plan.md` §4.11 (subject to the
  M1 spec).
- **2026-12-23** — Structured extraction confirmed for v1: typed
  `ClassificationQuery` extracts product/material/use/presentation/regime etc.
  and `missing_facets[]` for vague inputs; nothing invented.
- **2026-12-23** — Minimum query length: **15 visible characters** after
  normalization; schema `min_length=15`; API returns 422 `query_too_short`;
  Streamlit shows an inline error ("la consulta debe tener al menos 15
  caracteres") before calling the API.
- **2026-12-23** — Prompts: dedicated top-level `prompts/` folder,
  `prompts/<use_case>/<version>/<role>.j2`, one file per role, Jinja2 +
  `StrictUndefined`, versioned by directory, rendered by
  `shared/prompt_loader.py`, `prompt_version` echoed in responses. A prompt edit
  is a single `.j2` file change; no f-string prompts.
- **2026-12-23** — Legacy cross-cutting practices adopted where applicable
  (`plan.md` §4.13): factories, no import-time I/O, domain exceptions,
  liveness/readiness probes, usage ledger, idempotency, runtime toggles, cache,
  guardrails, never-logged list, input caps, contract/docs/container tests,
  evals CLI, smoke script, correlation ids.
- **2026-12-23** — `instructor` stays optional: `LLMClient` uses native
  structured output (`response_format: json_schema`); LiteLLM handles routing
  and fallback. Add `instructor` only if validation retries become painful.
- **2026-12-23** — No CORS for now (Streamlit calls the API server-side, no
  browser origin); moderation is an optional input-guardrail layer behind
  `MODERATION_ENABLED`, off by default.
- **2026-12-23** — All §9 gap defaults **adopted**: `NOTICE` at M1; upload
  limits; generic chunker for uploaded docs; endpoint list + degradation matrix;
  ~50-case golden set; reranker default; idempotency `unchanged`; transactional
  snapshot swap; M1 repo hygiene files. No open design questions remain.
