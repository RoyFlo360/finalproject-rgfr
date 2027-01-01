# Technologies

Python version, dependencies, models, prices and limits. Versions are the
resolved versions in the local environment (`uv.lock`); the declared range is
from `pyproject.toml`.

## Runtime

| Item | Value |
| --- | --- |
| Python | 3.14 (`requires-python = ">=3.14"`, ruff `target-version = "py314"`) |
| Package manager | `uv` (lockfile `uv.lock`, build backend `uv_build`) |
| License | Apache-2.0 (`LICENSE`, `NOTICE`) |
| Container base | `python:3.14-slim` |

## Dependencies (`pyproject.toml`)

| Package | Declared | Resolved | Used for |
| --- | --- | --- | --- |
| `fastapi` | `>=0.115` | 0.168.4 | HTTP app and routers |
| `uvicorn[standard]` | `>=0.30` | 0.58.0 | ASGI server |
| `pydantic-settings` | `>=2.5` | 2.16.4 | `Settings` in `src/customs_rag/shared/config.py` |
| `sqlalchemy` | `>=2.0` | 2.1.10 | engine/session, ORM |
| `alembic` | `>=1.13` | 1.20.1 | migrations |
| `psycopg[binary]` | `>=3.1` | 3.3.11 | Postgres driver (`postgresql+psycopg://`) |
| `pgvector` | `>=0.3` | 0.5.1 | `vector(1536)` column and operators |
| `redis` | `>=5.0` | 8.2.1 | readiness probe and cache |
| `structlog` | `>=24.1` | 26.1.0 | structured logging |
| `jinja2` | `>=3.1` | 3.1.6 | prompt templates (`src/customs_rag/shared/prompt_loader.py`) |
| `duckdb` | `>=1.0` | 2.0.1 | read-only snapshot source |
| `pypdf` | `>=5.0` | 7.4.2 | PDF extraction and GIR parsing |
| `python-docx` | `>=1.1` | 1.2.0 | DOCX extraction |
| `openpyxl` | `>=3.1` | 3.1.5 | XLSX extraction |
| `python-multipart` | `>=0.0.9` | 0.0.37 | multipart uploads on `/v1/ingest` |
| `openai` | `>=1.0` | 3.76.1 | embeddings adapter |
| `litellm` | `>=1.83,<2` | 1.115.0 | LLM routing and fallback |
| `tiktoken` | `>=0.7` | 0.14.0 | token counts (`cl100k_base`) |
| `logfire[fastapi,httpx]` | `>=6.0.1` | 6.3.0 | Pydantic Logfire export (spec 017; guarded no-op without `LOGFIRE_TOKEN`) |

Development group (`[dependency-groups] dev`):

| Package | Declared | Resolved | Used for |
| --- | --- | --- | --- |
| `pytest` | `>=8.3` | 9.2.0 | test runner |
| `pytest-bdd` | `>=8.0` | 9.0.1 | Gherkin features |
| `httpx` | `>=0.27` | 0.29.0 | TestClient HTTP, integration tests |
| `ruff` | `>=0.14` | 0.17.8 | lint (rules `E`, `F`, `W`, `I`, `B`, `UP`; line length 100, `E501` ignored) |
| `pyyaml` | `>=6.0` | 6.0.5 | reading `docker-compose.yml` in container tests |
| `mutmut` | `==3.8.1` | 3.8.1 | mutation testing (Linux container only) |

UI test group (`[dependency-groups] ui`):

| Package | Declared | Resolved | Used for |
| --- | --- | --- | --- |
| `playwright` | `>=1.49` | 1.66.1 | headless Chromium UI smoke (`@ui`), installed only with `--all-groups` or `--group ui` |

Reranker group (`[dependency-groups] rerank`, spec 026, optional):

| Package | Declared | Resolved | Used for |
| --- | --- | --- | --- |
| `sentence-transformers` | `>=3.0` | 6.3.0 | the optional cross-encoder reranker (`CrossEncoder`), lazy-imported inside the adapter |
| `torch` | `>=2.0` | 2.16.0+cpu | CPU-only wheel from the explicit `pytorch-cpu` index (`[tool.uv.sources] torch`); must be a direct member of the group or `[tool.uv.sources]` does not apply (transitive torch came from PyPI as `+cu132` and pulled 39 CUDA packages — a 10.2 GB image) |

`sentence-transformers` and `torch` are an **optional** group: the default
`uv sync` and the hermetic suite do not install them and use the no-op and fake
rerankers. Install with `uv sync --group rerank` (host) or through the image
(`uv sync --frozen --group rerank` in the Dockerfile); without the group the
adapter logs `reranker_unavailable` and keeps the fused order.

Pydantic itself (2.14.4 locally) arrives with FastAPI and pydantic-settings.

## Models

| Purpose | Model | Details |
| --- | --- | --- |
| Embeddings | OpenAI `text-embedding-3-small` | 1536 dimensions; batches of 100 (`EMBEDDING_BATCH_SIZE`); SQL column `vector(1536)` |
| LLM primary | `deepseek/deepseek-flash` (`LLM_PRIMARY_MODEL`) | via LiteLLM, native structured output `response_format: json_schema` with `strict: true`, `temperature: 0.0` |
| LLM fallback | `gpt-6-luna` (`LLM_FALLBACK_MODEL`) | tried once when the primary fails; `strict: false` (Pydantic schemas omit `additionalProperties: false`) and `reasoning_effort: "none"` (rejects `temperature=0` while reasoning is active); `generation.fallback_used=true` |
| Reranker | `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (`RERANK_MODEL`) | enabled by default (`RERANK_ENABLED=true`, spec 019); lazy optional import from the `rerank` dependency group (absent → no-op with `reranker_unavailable` warning); single-label model, `predict` returns raw logits, `_sigmoid` maps them to 0..1 `rerank_score` (spec 026); weights (~470 MB) prefetched at API startup with `huggingface_hub.snapshot_download` (transitive dependency of `sentence-transformers`) into the `hf_cache` volume, state at `GET /v1/rerank/status` (spec 027) |

The `LLMClient` port has two adapters: `LiteLLMClient` (real) and
`FakeLLMClient` (deterministic, selected by `LLM_FAKE=true`). `instructor` is
deliberately not a dependency (native structured output is used).

## Prices

Prices are settings (USD per 1 million tokens) in `src/customs_rag/shared/config.py`:

| Setting | Default | Applies to |
| --- | --- | --- |
| `PRICE_DEEPSEEK_FLASH_IN` | 0.15 | primary input |
| `PRICE_DEEPSEEK_FLASH_OUT` | 0.60 | primary output |
| `PRICE_GPT_6_LUNA_IN` | 0.10 | fallback input |
| `PRICE_GPT_6_LUNA_OUT` | 0.50 | fallback output |
| `PRICE_GPT_6_LUNA_CACHED_IN` | 0.01 | fallback cached input |
| `PRICE_EMBEDDING_PER_M` | 0.02 | embeddings |

Costs are computed from token counts and these prices and rounded to six
decimal places.

## Limits and caps

| Setting | Default | Where |
| --- | --- | --- |
| `MIN_QUERY_CHARS` | 10 | query minimum (visible chars) |
| `MAX_QUERY_CHARS` | 2000 | query maximum (`ClassificationRequest.query max_length=2000`) |
| `idempotency_key` | max 128 | request schema |
| `INGEST_MAX_FILE_MB` | 200 | upload size cap |
| `INGEST_ALLOWED_EXTENSIONS` | `.duckdb,.csv,.pdf,.html,.htm,.docx,.json,.txt` | upload allow-list |
| `LLM_MAX_OUTPUT_TOKENS` | 3000 | generation output cap (query reformulation `min(1024, LLM_MAX_OUTPUT_TOKENS)`; scope classifier `SCOPE_GATE_MAX_TOKENS`) |
| `SCOPE_GATE_MAX_TOKENS` | 256 | scope classifier output cap (tiny bounded call) |
| `AGENT_ENABLED` | false | bounded classification agent with read-only tools (spec 023; off keeps the deterministic pipeline) |
| `AGENT_MAX_STEPS` | 6 | agent model turns per request (1..8) |
| `AGENT_MAX_TOOL_CALLS` | 6 | agent tool executions per request (1..12) |
| `AGENT_TIMEOUT_SECONDS` | 60.0 | agent loop wall-clock ceiling (1.0..60.0) |
| `AGENT_MAX_COST_USD` | 0.06 | per-request agent loop spend cap, summed across turns (0.001..0.10) |
| `AGENT_TOOL_TOP_K` | 8 | results returned by one search/list tool (1..10) |
| `AGENT_TOOL_RESULT_MAX_CHARS` | 6000 | text per evidence item returned by a tool (200..8000) |
| `AGENT_MAX_ARGUMENT_CHARS` | 300 | max length of any string tool argument (20..500) |
| `AGENT_STEP_MAX_TOKENS` | 3000 | output cap per agent LLM turn (100..4000) |
| `SCOPE_GATE_TIMEOUT_SECONDS` | 10.0 | scope classifier provider timeout |
| `LLM_TIMEOUT_SECONDS` | 60.0 | provider call timeout |
| `EMBEDDING_BATCH_SIZE` | 100 | embedding batch size |
| `RETRIEVAL_TOP_K` | 8 | final candidates |
| `RRF_K` | 60 | reciprocal rank fusion constant |
| `HNSW_EF_SEARCH` | 40 | per-query HNSW effort |
| `ABSTENTION_THRESHOLD` | 0.70 | confidence threshold |
| `IDEMPOTENCY_CACHE_SIZE` | 256 | in-process idempotency entries |
| `CACHE_TTL_SECONDS` | 86400 | cache entry TTL |
| `SEMANTIC_CACHE_THRESHOLD` | 0.92 | semantic cache cosine threshold |
| `CACHE_ENABLED` | true | Redis exact + semantic response cache |
| `CACHE_LOG_ONLY` | false | log semantic cache hits without returning them |
| `RERANK_ENABLED` | true | cross-encoder rerank (no-op when the optional package is absent) |
| `LOGFIRE_ENABLED` / `LOGFIRE_TOKEN` | true / empty | Logfire export; empty token disables it (no import, no export) |
| `PROBE_TIMEOUT_SECONDS` | 2.0 | readiness probe timeout (0 < t ≤ 30) |

## Local environment

`uv pip list` (resolved in this workspace) reports the versions in the tables
above. The development machine ran the suite on Python 3.14 with `uv run`.

## Documentation tooling

`tests/test_docs_links.py` is standard library plus pytest: it checks
Markdown links and inline path tokens under `docs/` and `rules/`. No extra
dependency.
