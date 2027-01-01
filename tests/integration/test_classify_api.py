"""Integration tests: POST /v1/classify through the real app with fakes."""
# ruff: noqa: I001 - red phase: the modules imported here do not exist yet.
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from customs_rag.api.main import create_app
from customs_rag.classification.fakes import FakeClassificationRepository, FakeLLMClient
from customs_rag.classification.schemas import ClassificationResponse
from customs_rag.classification.service import ClassificationService
from customs_rag.corpus.fakes import FakeEmbedder, InMemoryChunkStore
from customs_rag.observability.trace_sink import FakeTraceSink
from customs_rag.retrieval.fakes import FakeSearcher
from customs_rag.retrieval.ports import ScoredChunk
from customs_rag.retrieval.rerank import NoopReranker
from customs_rag.retrieval.service import RetrievalService
from customs_rag.shared.config import get_settings
from customs_rag.shared.dependencies import (
    get_classification_repository, get_classification_service, get_lexicon_provider,
    get_retrieval_service, get_trace_sink)
from customs_rag.shared.exceptions import RetrievalUnavailableError
from tests.conftest import build_settings

QUERY = "leche en polvo descremada para importar a México"
OFF_TOPIC = "dame la receta de la tarta de manzana"
# No "tarta"/"manzana": plan §4.14 row 5 (no grounding + off-topic = 0 provider calls).
LEXICON = frozenset({"leche", "polvo", "descremada"})


def chunk(chunk_id: str, code: str, formatted: str, score: float = 0.9) -> ScoredChunk:
    """Scripted tariff chunk shared by the conversations, reviews and security tests."""
    meta = {"kind": "tariff_node", "level": "fraccion8", "code": code, "formatted_code": formatted,
            "chunk_id": chunk_id, "document_id": f"doc_{code}", "description": "Leche en polvo.",
            "igi_text": "45", "igi_kind": "ad_valorem", "igi_value": 45.0, "ige_text": "Ex.",
            "ige_kind": "exento", "ige_value": 0.0, "unit_name": "Kg",
            "ligie_version": "LIGIE-2022",
            "dataset_version": "2026.12.23.r0001", "validity_basis": "legal", "record_hash": "h1",
            "rate_effective_from": "2022-12-12",
            "parent_path": [{"level": "hs6", "code": "040210", "description": "En polvo"}]}
    return ScoredChunk(chunk_id=chunk_id, document_id=f"doc_{code}", metadata=meta, score=score,
                       vector_score=score, rerank_score=score, text=f"Fracción {formatted}.")


def hits(score: float = 0.9) -> list[ScoredChunk]:
    return [chunk("chunk_04021001", "04021001", "0402.10.01", score),
            chunk("chunk_04021099", "04021099", "0402.10.99", score)]


def _boom(*args, **kwargs):
    raise RetrievalUnavailableError("vector store down")


ExplodingSearcher = SimpleNamespace(vector_search=_boom, lexical_search=_boom, rate_filter=_boom)


def build_test_app(settings, *, searcher=None, llm=None, store=None, repo=None, trace=None):
    """Create the app with FakeLLM, scripted retrieval, fake repo/sink; return the fakes."""
    searcher = FakeSearcher(hits(), hits()) if searcher is None else searcher
    llm = FakeLLMClient() if llm is None else llm
    store = InMemoryChunkStore() if store is None else store
    repo = FakeClassificationRepository() if repo is None else repo
    trace = FakeTraceSink([]) if trace is None else trace
    retrieval = RetrievalService(searcher, FakeEmbedder(), NoopReranker(), settings)
    lexicon = lambda: LEXICON  # noqa: E731 - provider is Callable[[], frozenset[str]]
    service = ClassificationService(retrieval, llm, settings, lexicon_provider=lexicon,
                                    trace_sink=trace)
    app = create_app(settings)
    overrides = {get_settings: settings, get_classification_service: service,
                 get_classification_repository: repo, get_lexicon_provider: lexicon,
                 get_retrieval_service: retrieval, get_trace_sink: trace}
    for factory, value in overrides.items():
        app.dependency_overrides[factory] = lambda value=value: value
    return app, llm, store, repo, searcher


def test_answered_contract() -> None:
    app, llm, *_ = build_test_app(build_settings(ABSTENTION_THRESHOLD=0.05))
    response = TestClient(app).post("/v1/classify", json={"query": QUERY})
    assert response.status_code == 200
    body = ClassificationResponse.model_validate(response.json())
    assert body.status == "answered" and body.abstained is False
    assert body.request_id == response.headers["X-Request-Id"]
    assert body.trace_id == response.headers["X-Trace-Id"]
    assert body.review.endpoint == f"POST /v1/reviews/{body.request_id}"
    assert body.review.required is True and body.review.state == "pending"
    assert body.review.disclaimer.strip() and body.citations
    assert [(c.rank, c.code, c.formatted_code) for c in body.candidates] == [
        (1, "04021001", "0402.10.01"), (2, "04021099", "0402.10.99")]
    assert body.result is not None and body.result.description
    assert (body.result.code, body.result.formatted_code) == ("04021001", "0402.10.01")
    assert body.confidence is not None and body.confidence.band in {"high", "medium", "low"}
    assert body.query is not None and body.query.text == QUERY
    assert body.generation.prompt_version
    assert body.justification is not None and body.justification.steps
    assert all(step.citation_ids for step in body.justification.steps)
    assert llm.calls > 0


@pytest.mark.parametrize(("overrides", "searcher", "expected"), [
    ({"ABSTENTION_THRESHOLD": 0.99}, FakeSearcher(hits(0.2), hits(0.2)), "abstained"),
    ({}, FakeSearcher(), "no_evidence")])
def test_abstention_and_no_evidence(overrides, searcher, expected: str) -> None:
    app, *_ = build_test_app(build_settings(**overrides), searcher=searcher)
    response = TestClient(app).post("/v1/classify", json={"query": QUERY})
    assert response.status_code == 200
    body = ClassificationResponse.model_validate(response.json())
    assert (body.status, body.abstained, body.result) == (expected, True, None)
    if expected == "abstained":
        assert body.confidence is not None and body.confidence.band == "insufficient"
        assert body.confidence.threshold == pytest.approx(0.99)
    else:
        assert body.candidates == []


@pytest.mark.parametrize(("query", "code"), [
    ("hola", "validation_error"), ("leche pol", "validation_error"),
    ("leche\u200b\u200b pol", "query_too_short")])
def test_queries_below_the_visible_minimum_never_reach_the_llm(query: str, code: str) -> None:
    app, llm, *_ = build_test_app(build_settings())
    response = TestClient(app).post("/v1/classify", json={"query": query})
    assert response.status_code == 422 and llm.calls == 0
    error = response.json()["error"]
    assert error["code"] == code
    if code == "query_too_short":
        assert len(query) >= 10 and error["min_chars"] == 10


def test_out_of_scope_query_is_refused_with_zero_llm_calls() -> None:
    app, llm, *_ = build_test_app(build_settings())
    response = TestClient(app).post("/v1/classify", json={"query": OFF_TOPIC})
    assert response.status_code == 422 and llm.calls == 0
    error = response.json()["error"]
    assert error["code"] == "out_of_scope"
    assert error["message"] == ("Solo se aceptan consultas de clasificación de mercancías. "
                                "Describe el producto que quieres clasificar.")


def test_extra_field_is_rejected_and_unknown_route_404_and_wrong_method_405() -> None:
    client = TestClient(build_test_app(build_settings())[0])
    response = client.post("/v1/classify",
                           json={"query": "leche en polvo descremada", "bogus": 1})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert client.get("/v1/does-not-exist").status_code == 404
    assert client.get("/v1/classify").status_code == 405


@pytest.mark.parametrize(("searcher", "llm", "code"), [
    (ExplodingSearcher, None, "dependency_unavailable"),
    (None, FakeLLMClient(raise_on={"classification"}), "llm_unavailable")])
def test_dependency_and_llm_outages_map_to_503(searcher, llm, code: str) -> None:
    app, *_ = build_test_app(build_settings(), searcher=searcher, llm=llm)
    response = TestClient(app).post("/v1/classify", json={"query": QUERY})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == code


def test_idempotency_key_replays_the_stored_response() -> None:
    app, llm, *_ = build_test_app(build_settings(ABSTENTION_THRESHOLD=0.05))
    client = TestClient(app)
    payload = {"query": QUERY, "idempotency_key": "idem-001"}
    first = client.post("/v1/classify", json=payload)
    calls_after_first = llm.calls
    second = client.post("/v1/classify", json=payload)
    assert first.status_code == 200 and second.status_code == 200
    assert second.json()["request_id"] == first.json()["request_id"]
    assert llm.calls == calls_after_first


def test_generation_call_uses_the_3000_output_cap() -> None:
    app, llm, *_ = build_test_app(build_settings(ABSTENTION_THRESHOLD=0.05))
    response = TestClient(app).post("/v1/classify", json={"query": QUERY})
    assert response.status_code == 200
    assert llm.last_max_tokens["classification"] == 3000
