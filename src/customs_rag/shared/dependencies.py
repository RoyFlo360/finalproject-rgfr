"""Composition root: lazy factories for shared collaborators.

Every shared singleton (Settings, engine, session factory, probes and the
module services) is built here and nowhere else. Tests replace them through
``app.dependency_overrides`` or by calling ``cache_clear`` on the factory.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from customs_rag.shared.config import Settings, get_settings
from customs_rag.shared.database import build_engine, build_session_factory

Probe = Callable[[], tuple[bool, str]]

_LOCK = threading.RLock()
_ENGINES: dict[str, Engine] = {}
_LEXICON_TTL_SECONDS = 60.0
_SINGLETONS: dict[str, object] = {}


def _cached(key: str, build: Callable[[], object]) -> object:
    """Return the process-level singleton for ``key``, building it once.

    The service-level factories must be singletons: ``ClassificationService``
    holds the idempotency replay cache and the scope-gate classifier cache; a
    fresh instance per request would make both caches useless in production
    (observed: every ambiguous query paid the classifier).
    """
    with _LOCK:
        if key not in _SINGLETONS:
            _SINGLETONS[key] = build()
        return _SINGLETONS[key]


def get_engine() -> Engine:
    """The shared SQLAlchemy engine for ``Settings.DATABASE_URL`` (built on first use)."""
    settings = get_settings()
    url = settings.DATABASE_URL
    with _LOCK:
        engine = _ENGINES.get(url)
        if engine is None:
            engine = build_engine(url)
            _ENGINES[url] = engine
        return engine


def get_session_factory() -> sessionmaker[Session]:
    """A session factory bound to the shared engine."""
    return build_session_factory(get_engine())


def reset_engines() -> None:
    """Dispose and forget cached engines and singletons (tests and settings changes)."""
    with _LOCK:
        for engine in _ENGINES.values():
            engine.dispose()
        _ENGINES.clear()
        _SINGLETONS.clear()


async def _probe_database() -> tuple[bool, str]:
    """``SELECT 1`` with the probe timeout. Returns (ok, short detail)."""
    timeout = get_settings().PROBE_TIMEOUT_SECONDS

    def _run() -> None:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))

    try:
        await asyncio.wait_for(asyncio.to_thread(_run), timeout=timeout)
        return True, "ok"
    except Exception as exc:  # noqa: BLE001 - any failure means not ready
        return False, type(exc).__name__


async def _probe_redis() -> tuple[bool, str]:
    """``PING`` with the probe timeout. Returns (ok, short detail)."""
    client = None
    settings = get_settings()
    timeout = settings.PROBE_TIMEOUT_SECONDS
    try:
        from redis import asyncio as aioredis

        client = aioredis.from_url(
            settings.REDIS_URL,
            socket_connect_timeout=timeout,
            socket_timeout=timeout,
        )
        await asyncio.wait_for(client.ping(), timeout=timeout)
        return True, "ok"
    except Exception as exc:  # noqa: BLE001 - any failure means not ready
        return False, type(exc).__name__
    finally:
        if client is not None:
            try:
                await client.aclose()
            except Exception:  # noqa: BLE001 - closing a dead client is not a failure
                pass


def get_database_probe() -> Probe:
    """Readiness probe for Postgres/SQLite. Overridden in tests with a fake."""
    return _probe_database


def get_redis_probe() -> Probe:
    """Readiness probe for Redis. Overridden in tests with a fake."""
    return _probe_redis


# --- corpus / ingestion ----------------------------------------------------


def get_corpus_store():
    """The Postgres chunk store over the shared engine (also a CorpusReader)."""
    from customs_rag.corpus.adapters.store_postgres import PostgresChunkStore

    return PostgresChunkStore(get_engine())


def get_corpus_reader():
    """The read side of the corpus: snapshot summary, chunk lookup, lexicon."""
    return get_corpus_store()


def get_embedder():
    """FakeEmbedder under LLM_FAKE, otherwise the OpenAI embedding adapter."""
    settings = get_settings()
    if settings.LLM_FAKE:
        from customs_rag.corpus.fakes import FakeEmbedder

        return FakeEmbedder()
    from customs_rag.corpus.adapters.embedder_openai import OpenAIEmbedder

    return OpenAIEmbedder(
        settings.OPENAI_API_KEY,
        settings.EMBEDDING_MODEL,
        settings.EMBEDDING_DIMENSIONS,
        settings.EMBEDDING_BATCH_SIZE,
    )


def get_ingestion_service():
    """IngestionService over the store and embedder."""
    from customs_rag.corpus.service import IngestionService

    return IngestionService(get_corpus_store(), get_embedder(), settings=get_settings())


# --- classification --------------------------------------------------------


def get_llm_client():
    """FakeLLMClient under LLM_FAKE, otherwise the LiteLLM adapter (singleton)."""
    settings = get_settings()

    def _build():
        if settings.LLM_FAKE:
            from customs_rag.classification.fakes import FakeLLMClient

            return FakeLLMClient()
        from customs_rag.classification.llm_adapters import LiteLLMClient

        return LiteLLMClient(settings)

    return _cached(f"llm:{id(settings)}", _build)


def get_reranker():
    """The configured reranker (NoopReranker unless RERANK_ENABLED)."""
    from customs_rag.retrieval.rerank import build_reranker

    settings = get_settings()
    return _cached(f"reranker:{id(settings)}", lambda: build_reranker(settings))


def get_reranker_status():
    """The live status object of the configured reranker (spec 027)."""
    return get_reranker().status


def get_retrieval_service():
    """RetrievalService over the Postgres searcher, embedder and reranker."""
    from customs_rag.retrieval.adapters.postgres_searcher import PostgresChunkSearcher
    from customs_rag.retrieval.service import RetrievalService

    settings = get_settings()

    def _build():
        return RetrievalService(
            PostgresChunkSearcher(get_engine(), settings),
            get_embedder(),
            get_reranker(),
            settings,
        )

    return _cached(f"retrieval:{id(settings)}", _build)


def get_lexicon_provider() -> Callable[[], frozenset[str]]:
    """Corpus lexicon reader with a 60 s in-process cache and empty fallback (singleton)."""
    cache: dict[str, float | frozenset[str]] = {}

    def _lexicon() -> frozenset[str]:
        now = time.monotonic()
        cached_at = cache.get("at")
        cached_value = cache.get("value")
        if isinstance(cached_at, float) and isinstance(cached_value, frozenset) and (
            now - cached_at < _LEXICON_TTL_SECONDS
        ):
            return cached_value
        try:
            value = frozenset(get_corpus_reader().lexicon() or ())
        except Exception:  # noqa: BLE001 - a missing lexicon only weakens grounding
            return cache.get("value") if isinstance(cache.get("value"), frozenset) else frozenset()
        cache["at"] = now
        cache["value"] = value
        return value

    return _cached(f"lexicon:{id(get_settings())}", lambda: _lexicon)


def get_trace_sink():
    """Postgres trace sink (agent trace log + Logfire when enabled), Noop under LLM_FAKE."""
    from customs_rag.classification.repository import build_trace_sink
    from customs_rag.observability.logfire import wrap_with_logfire

    settings = get_settings()

    def _build():
        sink = build_trace_sink(get_engine(), fake=settings.LLM_FAKE, settings=settings)
        return wrap_with_logfire(sink, settings)

    return _cached(f"trace:{id(settings)}", _build)


def get_usage_ledger():
    """The in-process usage ledger singleton (spec 022)."""
    from customs_rag.observability.usage_ledger import UsageLedger

    return _cached(f"usage_ledger:{id(get_settings())}", UsageLedger)


def get_metrics_provider():
    """Zero-filled metrics in hermetic mode; SQL aggregation over the shared engine otherwise."""
    from customs_rag.observability.metrics import collect_metrics

    settings = get_settings()

    def _provider():
        if settings.LLM_FAKE:
            from customs_rag.observability.metrics import _zero_metrics

            return _zero_metrics(get_usage_ledger().totals())
        return collect_metrics(get_engine(), get_usage_ledger().totals())

    return _cached(f"metrics_provider:{id(settings)}", lambda: _provider)


def get_response_cache():
    """Classification response cache: Noop under LLM_FAKE or CACHE_ENABLED=false (spec 018)."""
    from customs_rag.classification.cache import build_response_cache

    settings = get_settings()
    return _cached(
        f"response_cache:{id(settings)}",
        lambda: build_response_cache(settings, get_embedder()),
    )


def get_classification_agent():
    """Bounded classification agent with read-only tools (spec 023, AGENT_ENABLED)."""
    from customs_rag.classification.agent import ClassificationAgent
    from customs_rag.classification.tools import ToolRegistry

    settings = get_settings()

    def _build():
        return ClassificationAgent(
            get_llm_client(),
            ToolRegistry(get_retrieval_service(), get_corpus_reader(), settings),
            settings,
            trace_sink=get_trace_sink(),
        )

    return _cached(f"classification_agent:{id(settings)}", _build)


def get_classification_service():
    """ClassificationService wired with retrieval, LLM, lexicon, trace, cache and ledger (singleton)."""
    from customs_rag.classification.service import ClassificationService

    settings = get_settings()

    def _build():
        return ClassificationService(
            get_retrieval_service(),
            get_llm_client(),
            settings,
            lexicon_provider=get_lexicon_provider(),
            trace_sink=get_trace_sink(),
            cache=get_response_cache(),
            usage_ledger=get_usage_ledger(),
            agent=get_classification_agent() if settings.AGENT_ENABLED else None,
        )

    return _cached(f"classification_service:{id(settings)}", _build)


def get_classification_repository():
    """The Postgres classification repository over the shared engine."""
    from customs_rag.classification.repository import PostgresClassificationRepository

    return _cached(
        f"classification_repo:{id(get_settings())}",
        lambda: PostgresClassificationRepository(get_engine()),
    )


__all__ = [
    "Probe",
    "Settings",
    "get_classification_repository",
    "get_classification_service",
    "get_corpus_reader",
    "get_corpus_store",
    "get_database_probe",
    "get_embedder",
    "get_engine",
    "get_ingestion_service",
    "get_lexicon_provider",
    "get_llm_client",
    "get_metrics_provider",
    "get_redis_probe",
    "get_reranker",
    "get_response_cache",
    "get_retrieval_service",
    "get_session_factory",
    "get_settings",
    "get_trace_sink",
    "get_usage_ledger",
    "reset_engines",
]
