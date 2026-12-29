"""Integration tests: /v1/usage and /v1/metrics endpoints (spec 022)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from customs_rag.api.main import create_app
from customs_rag.classification.cache import FakeResponseCache
from customs_rag.classification.fakes import FakeClassificationRepository, FakeLLMClient
from customs_rag.classification.schemas import ClassificationRequest
from customs_rag.classification.service import ClassificationService
from customs_rag.corpus.fakes import FakeEmbedder
from customs_rag.observability.trace_sink import FakeTraceSink
from customs_rag.observability.usage_ledger import UsageLedger
from customs_rag.retrieval.fakes import FakeSearcher
from customs_rag.retrieval.ports import ScoredChunk
from customs_rag.retrieval.rerank import NoopReranker
from customs_rag.retrieval.service import RetrievalService
from customs_rag.shared.config import get_settings
from customs_rag.shared.dependencies import (
    get_classification_repository,
    get_classification_service,
    get_lexicon_provider,
    get_metrics_provider,
    get_usage_ledger,
)
from tests.conftest import build_settings

QUERY = "leche en polvo descremada para importar a México"
LEXICON = frozenset({"leche", "polvo", "descremada"})


def _hit() -> ScoredChunk:
    meta = {"kind": "tariff_node", "level": "fraccion8", "code": "04021001",
            "formatted_code": "0402.10.01", "chunk_id": "chunk_04021001",
            "description": "Leche en polvo o en pastillas."}
    return ScoredChunk(chunk_id="chunk_04021001", document_id="doc_04021001", metadata=meta,
                       score=0.9, vector_score=0.9, rerank_score=0.9,
                       text="Fracción 0402.10.01: Leche en polvo.")


def _client_with(settings, *, ledger=None, metrics=None, service=None):
    app = create_app(settings)
    overrides = {
        get_settings: settings,
        get_classification_repository: FakeClassificationRepository(),
        get_lexicon_provider: lambda: LEXICON,
    }
    if ledger is not None:
        overrides[get_usage_ledger] = ledger
    if metrics is not None:
        overrides[get_metrics_provider] = metrics
    if service is not None:
        overrides[get_classification_service] = service
    for factory, value in overrides.items():
        app.dependency_overrides[factory] = lambda value=value: value
    return TestClient(app)


def test_usage_endpoint_is_zero_filled_for_a_fresh_ledger() -> None:
    settings = build_settings()
    client = _client_with(settings, ledger=UsageLedger())
    response = client.get("/v1/usage")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["calls"] == 0 and body["cost_usd"] == 0.0 and body["by_event"] == {}


def test_usage_endpoint_returns_recorded_totals() -> None:
    settings = build_settings()
    ledger = UsageLedger()
    ledger.record("classification", model="deepseek/deepseek-flash",
                  tokens_in=100, tokens_out=50, cost_usd=0.00012)
    ledger.record("scope_gate", tokens_in=10, tokens_out=5, cost_usd=0.000004)
    client = _client_with(settings, ledger=ledger)
    body = client.get("/v1/usage").json()
    assert body["calls"] == 2
    assert body["total_tokens"] == 165
    assert body["by_event"]["classification"]["total_tokens"] == 150
    assert body["by_event"]["scope_gate"]["output_tokens"] == 5


def test_metrics_endpoint_returns_provider_payload_or_zeros() -> None:
    settings = build_settings()
    client = _client_with(settings, metrics=lambda: {"requests": 2, "status_counts": {"answered": 2},
                                                     "stage_latency_ms": {"retrieve": 12.5}})
    body = client.get("/v1/metrics").json()
    assert body["requests"] == 2 and body["status_counts"] == {"answered": 2}
    assert body["stage_latency_ms"] == {"retrieve": 12.5}

    zero_client = _client_with(settings, metrics=lambda: {})
    response = zero_client.get("/v1/metrics")
    assert response.status_code == 200
    zero = response.json()
    assert zero["requests"] == 0 and zero["cache_hits"] == 0 and zero["abstention_rate"] == 0.0


def test_a_classification_call_books_the_usage_ledger() -> None:
    settings = build_settings(ABSTENTION_THRESHOLD=0.05)
    ledger = UsageLedger()
    llm = FakeLLMClient()
    retrieval = RetrievalService(FakeSearcher([_hit()], [_hit()]), FakeEmbedder(),
                                 NoopReranker(), settings)
    service = ClassificationService(retrieval, llm, settings,
                                    lexicon_provider=lambda: LEXICON,
                                    trace_sink=FakeTraceSink([]), usage_ledger=ledger)
    service.classify(ClassificationRequest(query=QUERY), request_id="req_1", trace_id="tr_1")
    totals = ledger.totals()
    assert totals["by_event"]["classification"]["calls"] == 1
    assert totals["input_tokens"] > 0 and totals["output_tokens"] > 0
    assert totals["by_event"]["classification"]["cost_usd"] == 0.0  # fake LLM costs nothing


def test_cache_hit_books_a_zero_cost_cache_hit() -> None:
    settings = build_settings(ABSTENTION_THRESHOLD=0.05)
    ledger = UsageLedger()
    cache = FakeResponseCache()
    llm = FakeLLMClient()
    retrieval = RetrievalService(FakeSearcher([_hit()], [_hit()]), FakeEmbedder(),
                                 NoopReranker(), settings)
    service = ClassificationService(retrieval, llm, settings,
                                    lexicon_provider=lambda: LEXICON,
                                    trace_sink=FakeTraceSink([]), cache=cache,
                                    usage_ledger=ledger)
    for _ in range(2):
        service.classify(ClassificationRequest(query=QUERY), request_id="req_1", trace_id="tr_1")
    totals = ledger.totals()
    assert totals["calls"] == 2 and totals["cache_hits"] == 1


def test_routes_are_declared_in_the_openapi_schema() -> None:
    settings = build_settings()
    schema = _client_with(settings).get("/openapi.json").json()
    assert "get" in schema["paths"]["/v1/usage"]
    assert "get" in schema["paths"]["/v1/metrics"]
