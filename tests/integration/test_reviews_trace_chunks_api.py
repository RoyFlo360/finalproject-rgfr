"""Integration tests: /v1/reviews, /v1/trace, /v1/chunks and /v1/snapshot."""
# ruff: noqa: I001 - red phase: the modules imported here do not exist yet.
from __future__ import annotations

from fastapi.testclient import TestClient

from customs_rag.api.main import create_app
from customs_rag.classification.fakes import FakeClassificationRepository, FakeLLMClient
from customs_rag.classification.schemas import ClassificationResponse
from customs_rag.classification.service import ClassificationService
from customs_rag.corpus.fakes import FakeEmbedder, InMemoryChunkStore
from customs_rag.corpus.schemas import SnapshotSummary
from customs_rag.observability.trace_sink import FakeTraceSink
from customs_rag.retrieval.fakes import FakeSearcher
from customs_rag.retrieval.ports import ScoredChunk
from customs_rag.retrieval.rerank import NoopReranker
from customs_rag.retrieval.service import RetrievalService
from customs_rag.shared.config import get_settings
from customs_rag.shared.dependencies import (
    get_classification_repository, get_classification_service, get_corpus_reader,
    get_lexicon_provider, get_trace_sink)
from tests.conftest import build_settings

QUERY = "leche en polvo descremada para importar"
LEXICON = frozenset({"leche", "polvo", "descremada"})
SUMMARY = SnapshotSummary(
    dataset_version="2026.12.23.r0001", schema_version="2", effective_as_of="2026-12-23",
    rows=26648, notes=266, nom=3305, gir=16, state="active", sha256="a" * 64, chunks=26648)
CHUNK = {"chunk_id": "chunk_04021001", "document_id": "doc_04021001",
         "text": "Fracción 0402.10.01 — Leche en polvo o en pastillas.", "token_count": 12,
         "metadata": {"code": "04021001", "level": "fraccion8", "kind": "tariff_node"}}


def _hits() -> list[ScoredChunk]:
    out = []
    for code, formatted in (("04021001", "0402.10.01"), ("04021099", "0402.10.99")):
        cid = f"chunk_{code}"
        meta = {"kind": "tariff_node", "code": code, "formatted_code": formatted, "chunk_id": cid,
                "document_id": f"doc_{code}", "level": "fraccion8",
                "description": "Leche en polvo.",
                "parent_path": [{"level": "hs6", "code": "040210", "description": "En polvo"}]}
        out.append(ScoredChunk(chunk_id=cid, document_id=f"doc_{code}", metadata=meta, score=0.9,
                               vector_score=0.9, rerank_score=0.9, text=f"Fracción {formatted}."))
    return out


class _Reader:
    """Fake CorpusReader: one seeded chunk and an optional active snapshot summary."""

    def __init__(self, chunks=None, summary=None):
        self._chunks = chunks or {}
        self._summary = summary

    def active_snapshot_summary(self):
        return self._summary

    def active_snapshot_id(self):
        return "snap_1" if self._summary else None

    def get_chunk(self, chunk_id):
        return self._chunks.get(chunk_id)

    def lexicon(self):
        return LEXICON


def build_test_app(settings, *, searcher=None, llm=None, store=None, repo=None, trace=None,
                   reader=None):
    """App with FakeLLM, scripted retrieval, fake repo/sink/reader; returns the fakes."""
    searcher = FakeSearcher(_hits(), _hits()) if searcher is None else searcher
    llm = FakeLLMClient() if llm is None else llm
    store = InMemoryChunkStore() if store is None else store
    repo = FakeClassificationRepository() if repo is None else repo
    trace = FakeTraceSink([]) if trace is None else trace
    reader = _Reader() if reader is None else reader
    lexicon = lambda: LEXICON  # noqa: E731 - provider is Callable[[], frozenset[str]]
    service = ClassificationService(
        RetrievalService(searcher, FakeEmbedder(), NoopReranker(), settings), llm, settings,
        lexicon_provider=lexicon, trace_sink=trace)
    app = create_app(settings)
    overrides = {get_settings: settings, get_classification_service: service,
                 get_classification_repository: repo, get_corpus_reader: reader,
                 get_lexicon_provider: lexicon, get_trace_sink: trace}
    for factory, value in overrides.items():
        app.dependency_overrides[factory] = lambda value=value: value
    return app, llm, store, repo, searcher


def _classify(client: TestClient) -> ClassificationResponse:
    response = client.post("/v1/classify", json={"query": QUERY})
    assert response.status_code == 200, response.text
    return ClassificationResponse.model_validate(response.json())


def test_review_accepted_is_stored_and_returns_record() -> None:
    settings = build_settings(ABSTENTION_THRESHOLD=0.05)
    client = TestClient(build_test_app(settings)[0])
    answer = _classify(client)
    response = client.post(f"/v1/reviews/{answer.request_id}",
                           json={"reviewer": "ana", "decision": "accepted",
                                 "final_code": "04021001"})
    assert response.status_code == 200
    body = response.json()
    assert body["request_id"] == answer.request_id
    assert body["reviewer"] == "ana" and body["decision"] == "accepted"
    assert body["final_code"] == "04021001" and body["reviewed_at"]


def test_review_with_invalid_decision_is_validation_error() -> None:
    client = TestClient(build_test_app(build_settings(ABSTENTION_THRESHOLD=0.05))[0])
    answer = _classify(client)
    response = client.post(f"/v1/reviews/{answer.request_id}",
                           json={"reviewer": "ana", "decision": "bogus"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_review_unknown_request_id_is_404_not_found() -> None:
    client = TestClient(build_test_app(build_settings())[0])
    response = client.post("/v1/reviews/req_missing",
                           json={"reviewer": "ana", "decision": "accepted"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_trace_returns_events_for_a_classified_request() -> None:
    client = TestClient(build_test_app(build_settings(ABSTENTION_THRESHOLD=0.05))[0])
    answer = _classify(client)
    response = client.get(f"/v1/trace/{answer.trace_id}")
    assert response.status_code == 200
    body = response.json()
    assert body["trace_id"] == answer.trace_id
    assert isinstance(body["events"], list)


def test_unknown_trace_is_404() -> None:
    client = TestClient(build_test_app(build_settings())[0])
    response = client.get("/v1/trace/tr_missing")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_chunk_lookup_returns_contract_fields_and_unknown_is_404() -> None:
    reader = _Reader(chunks={"chunk_04021001": CHUNK})
    app, *_ = build_test_app(build_settings(), reader=reader)
    client = TestClient(app)
    found = client.get("/v1/chunks/chunk_04021001")
    assert found.status_code == 200
    assert found.json() == CHUNK
    missing = client.get("/v1/chunks/chunk_missing")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


def test_snapshot_is_404_while_no_snapshot_is_active() -> None:
    client = TestClient(build_test_app(build_settings())[0])
    response = client.get("/v1/snapshot")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_snapshot_summary_is_returned_when_seeded() -> None:
    app, *_ = build_test_app(build_settings(), reader=_Reader(summary=SUMMARY))
    response = TestClient(app).get("/v1/snapshot")
    assert response.status_code == 200
    body = response.json()
    assert body["dataset_version"] == "2026.12.23.r0001"
    assert (body["rows"], body["notes"], body["nom"], body["gir"], body["chunks"]) == (
        26648, 266, 3305, 16, 26648)
    assert body["state"] == "active" and body["sha256"] == "a" * 64
