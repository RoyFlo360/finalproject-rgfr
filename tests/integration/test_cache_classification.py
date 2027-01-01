"""Integration tests: response cache wiring in ClassificationService (spec 018)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from customs_rag.api.main import create_app
from customs_rag.classification.cache import FakeResponseCache
from customs_rag.classification.fakes import FakeClassificationRepository, FakeLLMClient
from customs_rag.classification.schemas import ClassificationRequest, ClassificationResponse
from customs_rag.classification.service import ClassificationService
from customs_rag.corpus.fakes import FakeEmbedder
from customs_rag.observability.trace_sink import FakeTraceSink
from customs_rag.retrieval.fakes import FakeSearcher
from customs_rag.retrieval.ports import ScoredChunk
from customs_rag.retrieval.rerank import NoopReranker
from customs_rag.retrieval.service import RetrievalService
from customs_rag.shared.config import get_settings
from customs_rag.shared.dependencies import (
    get_classification_repository,
    get_classification_service,
    get_lexicon_provider,
)
from tests.conftest import build_settings

QUERY = "leche en polvo descremada para importar a México"
LEXICON = frozenset({"leche", "polvo", "descremada"})


def _hit() -> ScoredChunk:
    meta = {"kind": "tariff_node", "level": "fraccion8", "code": "04021001",
            "formatted_code": "0402.10.01", "chunk_id": "chunk_04021001",
            "description": "Leche en polvo o en pastillas.", "igi_kind": "ad_valorem",
            "igi_value": 45.0, "ige_kind": "exento", "ige_value": 0.0, "unit_name": "Kg"}
    return ScoredChunk(chunk_id="chunk_04021001", document_id="doc_04021001", metadata=meta,
                       score=0.9, vector_score=0.9, rerank_score=0.9,
                       text="Fracción 0402.10.01: Leche en polvo.")


def _service(settings, *, cache=None, trace=None, llm=None, searcher=None):
    llm = llm or FakeLLMClient()
    searcher = searcher or FakeSearcher([_hit()], [_hit()])
    trace = trace if trace is not None else FakeTraceSink([])
    retrieval = RetrievalService(searcher, FakeEmbedder(), NoopReranker(), settings)
    service = ClassificationService(
        retrieval, llm, settings, lexicon_provider=lambda: LEXICON,
        trace_sink=trace, cache=cache,
    )
    return service, llm, trace


def _app(service, settings):
    app = create_app(settings)
    repo = FakeClassificationRepository()
    for factory, value in (
        (get_settings, settings), (get_classification_service, service),
        (get_classification_repository, repo), (get_lexicon_provider, lambda: LEXICON),
    ):
        app.dependency_overrides[factory] = lambda value=value: value
    return app


def test_second_identical_query_hits_the_cache_with_no_llm_calls() -> None:
    settings = build_settings(ABSTENTION_THRESHOLD=0.05)
    cache = FakeResponseCache()
    service, llm, trace = _service(settings, cache=cache)
    app = _app(service, settings)
    first_llm_calls = None
    with TestClient(app) as client:
        first = client.post("/v1/classify", json={"query": QUERY})
        assert first.status_code == 200, first.text
        first_llm_calls = llm.calls
        second = client.post("/v1/classify", json={"query": QUERY})
        assert second.status_code == 200, second.text
    first_body = ClassificationResponse.model_validate(first.json())
    second_body = ClassificationResponse.model_validate(second.json())
    assert first_body.generation.cache_hit == "miss"
    assert second_body.generation.cache_hit == "hit"
    assert llm.calls == first_llm_calls  # hit made no provider call
    assert second_body.request_id == second.headers["X-Request-Id"]
    assert second_body.request_id != first_body.request_id
    assert second_body.trace_id == second.headers["X-Trace-Id"]
    assert second_body.review.endpoint == f"POST /v1/reviews/{second_body.request_id}"
    assert second_body.result is not None and first_body.result is not None
    assert second_body.result.code == first_body.result.code
    stages = [event["stage"] for event in trace.events]
    assert stages.count("cache") == 2
    hits = [event["data"]["hit"] for event in trace.events if event["stage"] == "cache"]
    assert hits == [False, True]


def test_different_query_is_a_cache_miss() -> None:
    settings = build_settings(ABSTENTION_THRESHOLD=0.05)
    cache = FakeResponseCache()
    service, llm, _ = _service(settings, cache=cache)
    classify = lambda q: service.classify(  # noqa: E731 - tiny test helper
        ClassificationRequest(query=q), request_id="req_x", trace_id="tr_x"
    )
    classify(QUERY)
    before = llm.calls
    answer = classify("camisetas de algodón para caballero")
    assert answer.generation.cache_hit == "miss"
    assert llm.calls > before


def test_refused_query_never_reads_or_writes_the_cache() -> None:
    settings = build_settings()
    cache = FakeResponseCache()
    service, llm, _ = _service(settings, cache=cache)
    app = _app(service, settings)
    with TestClient(app) as client:
        response = client.post("/v1/classify", json={"query": "dame la receta de la tarta de manzana"})
    assert response.status_code == 422
    assert cache.lookups == [] and cache.stores == []
    assert llm.calls == 0


def test_no_evidence_is_a_cache_miss_and_is_not_stored() -> None:
    settings = build_settings()
    cache = FakeResponseCache()
    service, _, _ = _service(settings, cache=cache, searcher=FakeSearcher())
    answer = service.classify(
        ClassificationRequest(query=QUERY), request_id="req_x", trace_id="tr_x"
    )
    assert answer.status == "no_evidence"
    assert cache.lookups and cache.stores == []


def test_service_without_cache_keeps_existing_behaviour() -> None:
    settings = build_settings(ABSTENTION_THRESHOLD=0.05)
    service, llm, trace = _service(settings)
    answer = service.classify(
        ClassificationRequest(query=QUERY), request_id="req_x", trace_id="tr_x"
    )
    assert answer.status == "answered"
    assert answer.generation.cache_hit == "miss"
    assert "cache" not in [event["stage"] for event in trace.events]
    assert llm.calls > 0
