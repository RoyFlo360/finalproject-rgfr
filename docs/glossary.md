# Glossary

Terms and concepts used across `docs/` and `rules/`.

| Term | Meaning |
| --- | --- |
| **PACA** | **Product Analysis & Classification Agent** — the product name of this system (decided 2026-12-29, spec 013). The browser title, UI lockup and OpenAPI `info.title` show `PACA — Product Analysis & Classification Agent`; the Python package stays `customs_rag` and the container image tag stays `customs-rag:local`. |
| **LIGIE** | Ley de los Impuestos Generales de Importación y de Exportación — the Mexican tariff law (LIGIE 2022 here). The corpus and every response carry a `ligie_version` such as `LIGIE-2022`. |
| **HS** | Harmonized System — the international nomenclature of the World Customs Organization. HS2 = chapter (2 digits), HS4 = heading (4 digits), HS6 = subheading (6 digits). |
| **NICO** | Número de Identificación Comercial — the 2-digit national commercial identifier added after the 8-digit fracción to make a 10-digit code (`nico10`). |
| **Fracción** | The 8-digit Mexican tariff line (`fraccion8`), e.g. `0402.10.01`. The legal unit at which the rate is set. |
| **NICO10** | The 10-digit code formed by a fracción plus its 2-digit NICO; the deepest hierarchy level in the corpus. |
| **fraccion8** | The 8-digit fracción code (level name in the corpus: `fraccion8`). |
| **GIR** | Reglas Generales de Interpretación — the six general interpretive rules (GIR 1–6) that govern how the tariff is applied. Included in the corpus as `gir_rule` chunks (`GIR-1`..`GIR-6`). |
| **Reglas Complementarias** | Complementary rules (numbered 1ª–10ª) that accompany the GIR. Included in the corpus as `gir_rule` chunks (`RC-1`..`RC-10`). |
| **NOM** | Norma Oficial Mexicana — a Mexican official standard. NOM requirements attached to a fracción (e.g. `NOM-222-SCFI/SAGARPA-2018`) are corpus chunks of kind `nom_requirement`. |
| **IGI** | Impuesto General de Importación — the general import duty. Stored in chunk metadata (`igi_text`, `igi_kind`, `igi_value`), never embedded. |
| **IGE** | Impuesto General de Exportación — the general export duty. Stored in chunk metadata (`ige_text`, `ige_kind`, `ige_value`), never embedded. |
| **Rate kind** | The classification of a rate: `ad_valorem`, `exento`, `prohibida`, `especifica`, `compuesta`, `desconocida`. Decimal values are kept only for `ad_valorem` and `exento`. |
| **dataset_version** | The version of the customs data snapshot, e.g. `2026.12.23.r0001`. Carried on chunks, citations and answers. |
| **ligie_version** | The LIGIE edition of the snapshot, e.g. `LIGIE-2022`. |
| **Snapshot** | A versioned ingestion input: the DuckDB file (plus notes, NOM, source documents and the GIR PDF) or a set of uploaded files. Recorded in `dataset_snapshots` with state `active`, `superseded` or `failed`. Only one snapshot is active at a time. |
| **Ingest run** | One execution of the eight-stage pipeline, recorded in `ingest_runs` with status `queued`, `running`, `completed`, `failed` or `unchanged` and a per-stage report. |
| **Replace / append** | The two ingestion modes. Replace swaps the active snapshot (new row active, old row superseded); append adds documents and chunks to the active snapshot. |
| **Lexicon / corpus_lexicon** | The set of folded content tokens (length ≥ 4, non-stopword) from tariff descriptions, national notes and NOM scopes, rebuilt on every snapshot swap and stored in `corpus_lexicon`. Used by the deterministic scope gate for product grounding. |
| **Chunk** | One indexed unit of corpus text with a deterministic id and a metadata record. Kinds: `tariff_node`, `national_note`, `nom_requirement`, `gir_rule`, `uploaded_doc`. |
| **Strategy** | How a document is chunked. Principal: `hierarchical_structural` (one chunk per hierarchy node, all levels, ancestor path in text). Uploads: `recursive` generic chunker. |
| **Ancestor path** | The chain of parent nodes (hs2 → hs4 → hs6 → fraccion8 → nico10) emitted in a tariff chunk's text and in its metadata as `parent_path`. |
| **Scope gate** | The domain-scope gate (plan §4.14): a deterministic screen plus a tiny classifier for ambiguous rows that decides whether a request is a customs product-classification request. Off-topic requests are refused with HTTP 422 `out_of_scope` and zero provider calls. |
| **Product grounding** | The scope-gate signal that at least one content token of the query appears in the corpus lexicon. |
| **Customs signal** | The scope-gate signal of a tariff code pattern, trade vocabulary or a rate-question intent. It always wins. |
| **GateDecision** | The scope gate's verdict: `in_scope`, `reason_code` (incl. `prompt_injection`, spec 016), `via` (`deterministic`, `classifier`, `degraded`, `disabled`), `llm_calls`, `cached`. |
| **Prompt-injection intent** | The scope-gate signal (`prompt_injection_intent`, `PROMPT_INJECTION_PATTERNS`) for role-play, instruction-override, system-prompt extraction, jailbreak or framework questions; with no customs signal it is refused deterministically (`out_of_scope`, reason `prompt_injection`, zero provider calls). |
| **Reformulation** | One LLM structured call that turns the user's description into a `search_query`, 1–3 `variants` and the extracted `ClassificationQuery` fields. No invented codes or facts. |
| **Variant** | An alternative query string returned by reformulation; each is embedded and searched, then fused. |
| **RRF** | Reciprocal Rank Fusion — merging ranked lists by summing `1 / (k + rank)` with `k = 60`. Rank-based, so vector and lexical scores need no normalization. |
| **HNSW** | Hierarchical Navigable Small World — the approximate nearest-neighbour index used on `chunks.embedding` with `vector_cosine_ops`, `m=16`, `ef_construction=128`, `ef_search` per query. Operator `<=>` is cosine distance. |
| **Hybrid retrieval** | Vector search plus lexical Spanish full-text search (`content_tsv`), fused by RRF and optionally reranked. |
| **Rate filter path** | A structured JSONB filter over chunk metadata (`igi_kind`, `ige_kind`, `igi_min`, `igi_max`) used for rate questions; it never embeds or runs semantic search. |
| **Reranker** | Optional cross-encoder (`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`), disabled by default; a no-op keeps the fused order. |
| **ScoredChunk** | The retrieval result record: `chunk_id`, `document_id`, `text`, `metadata`, `score`, `vector_score`, `lexical_score`, `rerank_score`. |
| **RetrievalResult** | The retrieval service result: `candidates`, `stages_ms`, `query_variants`, `used_rate_filter`. |
| **Confidence rubric** | The deterministic score: `0.40 * retrieval_similarity + 0.30 * rerank_score + 0.15 * candidate_agreement + 0.15 * evidence_coverage`. LLM self-report is advisory only. |
| **Confidence band** | `high` (score ≥ 0.75), `medium` (0.50 ≤ score < 0.75), `low` (< 0.50), `insufficient` (abstained). The UI colors by the numeric score: ≥ 75 % green, 50–74 % yellow, < 50 % red — an abstained 65 % answer is yellow with the abstention note. |
| **Abstention** | The explicit "not enough evidence" outcome: `status="abstained"`, `abstained=true`, `result=null`, band `insufficient`, `missing_evidence` populated, `chosen_candidate` populated when the generator chose a chunk (spec 025; the abstained card header shows it, else the rank-1 candidate). Triggered when the score is below `ABSTENTION_THRESHOLD` (0.70) or no chosen chunk exists. |
| **no_evidence** | Status returned when retrieval finds no chunks at all: `abstained=true`, `candidates=[]`, retry guidance in `missing_evidence`. |
| **missing_evidence** | A list of `{kind, detail, needed_to_decide}` describing what was needed to decide, e.g. a missing rule or a missing product facet. |
| **Citation** | A reference from an answer back to a chunk with its provenance: `citation_id`, `chunk_id`, `kind`, `label`, `record_id`, `record_hash`, `dataset_version`, `source_*`, `page`, `section`. |
| **Justification step** | A claim in `justification.steps` with `evidence_chunk_ids`, `citation_ids` and optional `rule_id`. A step with no existing evidence id is removed by the output guardrail. |
| **Guardrails** | Input (length, scope gate, injection), retrieval (minimum evidence, else `no_evidence`) and output (schema, citation coverage, unsupported-claim stripping) checks. |
| **Fallback (LLM)** | Two meanings: the `gpt-6-luna` model tried once when the primary fails; and the reformulation fallback (`source="fallback"`, confidence ≤ 0.5) when the LLM is unavailable. |
| **LLM_FAKE** | Setting that selects the deterministic `FakeLLMClient` (and fake embedder) so end-to-end paths run without provider calls. |
| **Trace event** | A row in `trace_events` per stage (`scope_gate`, `cache`, `reformulate`, `retrieve`, `rerank`, `generate`, `guard`), carrying counts and decisions but never the query text. |
| **Response cache** | The classification response cache (spec 018): exact key = SHA-256 of the normalized query inside a bucket (`PROMPT_VERSION` + canonical `rate_filter`), semantic index `paca_cache_semantic` over Redis Stack (bucket TAG = `bucket_tag()`, hex SHA-256; HNSW cosine, threshold `SEMANTIC_CACHE_THRESHOLD`). A hit returns the stored response with the current ids, `generation.cache_hit="hit"`, and a `cache` trace stage; `CACHE_LOG_ONLY` logs semantic hits without returning them. Redis errors degrade to a miss. |
| **bucket / bucket_tag** | `bucket_for(settings, rate_filter)` = `<PROMPT_VERSION>:<none|rate_filter json>`; `bucket_tag(bucket)` = its hex SHA-256, the only safe RediSearch TAG value (`-` and `:` break the TAG query). |
| **Usage ledger** | In-process thread-safe `UsageLedger` (spec 022) recording `classification` and `scope_gate` calls (tokens, cost, cache_hit); `GET /v1/usage` returns the running totals and `by_event`. A restart starts at zero. |
| **Metrics** | `GET /v1/metrics` (spec 022): aggregate `requests`, `status_counts`, `abstention_rate`, `scope_gate_refusals`, `scope_gate_degraded`, `retrieval_candidate_avg`, `citation_coverage_avg`, `stage_latency_ms`, `cache_hits`, `cache_misses` and `usage`, computed from `trace_events` + `request_log` + the ledger (`compute_metrics`, `collect_metrics`). |
| **Logfire** | Pydantic Logfire export (spec 017): off unless `LOGFIRE_ENABLED` and `LOGFIRE_TOKEN` are set; `LogfireTraceSink` forwards stage events with never-logged keys dropped and values capped at 400 characters. |
| **Agent trace log** | One plain-text file per classification call under `evals/logs_agent_trace/` named `<level>-<timestamp>.txt` (`info` answered, `warning` abstained/refused, `error` 5xx), in the `evals/example_run_completition.txt` layout: `SESSION`, `INPUT`, `AUDIT TRAIL`, `TOOLS` (agent calls), `RESULT`, `ISSUES`. Written by `AgentTraceSink` / `AgentTraceMiddleware` (spec 015); since spec 024 the local file carries `user_query`/`search_query` in `INPUT` and the agent tool calls with `why` in `TOOLS` (chunk/argument text still never). |
| **Bounded agent (tool loop)** | The optional `AGENT_ENABLED` path of spec 023: `ClassificationAgent` (`src/customs_rag/classification/agent.py`) runs a hard-bounded loop of `ToolCapableLLMClient` turns over the read-only `ToolRegistry` (`src/customs_rag/classification/tools.py`) and returns the same `GroundedAnswer`; any stop reason other than `completed` falls back to the deterministic generation. Off by default. |
| **ToolRegistry / `why`** | The fixed allow-list of read-only agent tools (`search_corpus`, `get_chunk`, `get_hierarchy_path`, `get_rates`, `get_nom_requirements`, `get_national_notes`); every call carries a required closed-enum `why` (`search`, `compare_candidates`, `lookup_rates`, `lookup_nom`, `lookup_notes`, `lookup_path`, `lookup_chunk`) logged in the `tool:<name>` trace row. Tool evidence is unscored and citable. |
| **request_id / trace_id** | Per-request correlation ids (`req_` / `tr_` + 16 hex), assigned by the correlation middleware, echoed as headers and in the response body. |
| **query_hash** | The hash logged in place of the query text. |
| **Idempotency key** | Optional client-supplied key; store key is `sha256(key + "\x00" + normalized_query)`. A replay returns the stored response without a provider call. |
| **Review decision** | A reviewer's record persisted in `review_decisions`: `request_id`, `reviewer`, `decision` (accepted, rejected, modified), `final_code`, `comment`. Feeds the golden set. |
| **Conversation** | A persisted chat (`conv_<ulid>`) in `conversations`, holding its messages in `conversation_messages` (message ids `msg_<ulid>`). |
| **Golden set** | In-repo JSON of hand-labelled cases (`id`, `query`, `expected_codes`, `category`) scored by recall@k, MRR, top-1/top-3 accuracy, abstention precision and citation coverage. |
| **PLANNED — not yet implemented** | Marker used in `docs/` for behaviour that is specified but not built. |
| **Snapshot manifest** | The `manifest.json` next to the DuckDB snapshot: `dataset_version`, `schema_version`, `effective_as_of`, row counts. |
| **Provenance** | The chain that ties a chunk or citation to its source: snapshot version, record id and hash, source document id, URL, SHA-256, page/section, validity dates. |
