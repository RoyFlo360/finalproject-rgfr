"""Performance tests: provider call counts for deterministic, ambiguous and answered paths."""
# ruff: noqa: I001 - red phase: the modules imported here do not exist yet.
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from customs_rag.api.main import create_app
from customs_rag.classification.fakes import FakeClassificationRepository, FakeLLMClient
from customs_rag.classification.schemas import ClassificationResponse
from customs_rag.classification.service import ClassificationService
from customs_rag.corpus.fakes import FakeEmbedder
from customs_rag.observability.trace_sink import FakeTraceSink
from customs_rag.retrieval.fakes import FakeSearcher
from customs_rag.retrieval.ports import ScoredChunk
from customs_rag.retrieval.rerank import NoopReranker
from customs_rag.retrieval.service import RetrievalService
from customs_rag.shared.config import get_settings
from customs_rag.shared.dependencies import (
    get_classification_repository, get_classification_service, get_lexicon_provider,
    get_trace_sink)
from tests.conftest import build_settings

pytestmark = pytest.mark.performance

LEXICON = frozenset({"leche", "polvo", "descremada"})
REFUSAL = "dame la receta de la tarta de manzana"
IN_SCOPE = "leche en polvo descremada para importar a México"
AMBIGUOUS = "producto nuevo para revisar"
HIT = ScoredChunk(chunk_id="chunk_04021001", document_id="doc_04021001", score=0.9,
                  vector_score=0.9, rerank_score=0.9, text="Fracción 0402.10.01.",
                  metadata={"kind": "tariff_node", "code": "04021001",
                            "formatted_code": "0402.10.01", "level": "fraccion8",
                            "description": "Leche en polvo."})


def _app(settings, embedder=None, llm=None):
    """App wired with fakes and counters; returns (app, llm, embedder)."""
    llm = FakeLLMClient() if llm is None else llm
    embedder = FakeEmbedder() if embedder is None else embedder
    searcher = FakeSearcher([HIT], [HIT])
    lexicon = lambda: LEXICON  # noqa: E731 - provider is Callable[[], frozenset[str]]
    retrieval = RetrievalService(searcher, embedder, NoopReranker(), settings)
    service = ClassificationService(retrieval, llm, settings, lexicon_provider=lexicon,
                                    trace_sink=FakeTraceSink([]))
    app = create_app(settings)
    overrides = {get_settings: settings, get_classification_service: service,
                 get_classification_repository: FakeClassificationRepository(),
                 get_lexicon_provider: lexicon, get_trace_sink: FakeTraceSink([])}
    for factory, value in overrides.items():
        app.dependency_overrides[factory] = lambda value=value: value
    return app, llm, embedder


def test_deterministic_refusal_makes_zero_provider_calls() -> None:
    app, llm, embedder = _app(build_settings())
    response = TestClient(app).post("/v1/classify", json={"query": REFUSAL})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "out_of_scope"
    assert llm.calls == 0
    assert embedder.calls == []


def test_deterministic_in_scope_skips_the_scope_classifier() -> None:
    app, llm, _ = _app(build_settings(ABSTENTION_THRESHOLD=0.05))
    response = TestClient(app).post("/v1/classify", json={"query": IN_SCOPE})
    assert response.status_code == 200
    assert llm.scope_calls == 0
    assert llm.reformulate_calls <= 1
    assert llm.classify_calls <= 1
    assert llm.calls <= 2


def test_ambiguous_query_uses_exactly_one_scope_classifier_call() -> None:
    app, llm, _ = _app(build_settings(ABSTENTION_THRESHOLD=0.05))
    response = TestClient(app).post("/v1/classify", json={"query": AMBIGUOUS})
    assert response.status_code == 200
    assert llm.scope_calls == 1


def test_embedding_calls_stay_within_variants_plus_one() -> None:
    app, _, embedder = _app(build_settings(ABSTENTION_THRESHOLD=0.05))
    response = TestClient(app).post("/v1/classify", json={"query": IN_SCOPE})
    assert response.status_code == 200
    body = ClassificationResponse.model_validate(response.json())
    variants = len(body.query.variants) if body.query else 0
    assert len(embedder.calls) <= variants + 1
