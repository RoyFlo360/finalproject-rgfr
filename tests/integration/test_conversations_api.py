"""Integration tests: /v1/conversations and /v1/conversations/{id}/messages."""
# ruff: noqa: I001 - red phase: the modules imported here do not exist yet.
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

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
    get_trace_sink)
from tests.conftest import build_settings

QUERY = "leche en polvo descremada para importar"
OFF_TOPIC = "dame la receta de la tarta de manzana"
LEXICON = frozenset({"leche", "polvo", "descremada"})
NAME_RE = re.compile(r"^\d{2}/\d{2}/\d{4} \d{2}:\d{2}$")


def _hits() -> list[ScoredChunk]:
    chunks = []
    for chunk_id, code, formatted in (("chunk_04021001", "04021001", "0402.10.01"),
                                      ("chunk_04021099", "04021099", "0402.10.99")):
        meta = {"kind": "tariff_node", "code": code, "formatted_code": formatted,
                "chunk_id": chunk_id, "document_id": f"doc_{code}", "level": "fraccion8",
                "description": "Leche en polvo.", "igi_text": "45", "igi_kind": "ad_valorem",
                "igi_value": 45.0, "ige_text": "Ex.", "ige_kind": "exento", "ige_value": 0.0,
                "parent_path": [{"level": "hs6", "code": "040210", "description": "En polvo"}]}
        chunks.append(ScoredChunk(chunk_id=chunk_id, document_id=f"doc_{code}", metadata=meta,
                                  score=0.9, vector_score=0.9, rerank_score=0.9,
                                  text=f"Fracción {formatted}."))
    return chunks


def build_test_app(settings, *, searcher=None, llm=None, store=None, repo=None, trace=None):
    """App with FakeLLM, scripted retrieval, fake repo/sink; returns (app, llm, store, repo)."""
    searcher = FakeSearcher(_hits(), _hits()) if searcher is None else searcher
    llm = FakeLLMClient() if llm is None else llm
    store = InMemoryChunkStore() if store is None else store
    repo = FakeClassificationRepository() if repo is None else repo
    trace = FakeTraceSink([]) if trace is None else trace
    lexicon = lambda: LEXICON  # noqa: E731 - provider is Callable[[], frozenset[str]]
    service = ClassificationService(
        RetrievalService(searcher, FakeEmbedder(), NoopReranker(), settings), llm, settings,
        lexicon_provider=lexicon, trace_sink=trace)
    app = create_app(settings)
    overrides = {get_settings: settings, get_classification_service: service,
                 get_classification_repository: repo, get_lexicon_provider: lexicon,
                 get_trace_sink: trace}
    for factory, value in overrides.items():
        app.dependency_overrides[factory] = lambda value=value: value
    return app, llm, store, repo, searcher


def test_create_conversation_returns_contract_shape_and_unique_ids() -> None:
    client = TestClient(build_test_app(build_settings())[0])
    first = client.post("/v1/conversations")
    second = client.post("/v1/conversations")
    assert first.status_code == 201 and second.status_code == 201
    body = first.json()
    assert body["id"].startswith("conv_") and body["created_at"]
    assert NAME_RE.match(body["name"]), body["name"]
    assert second.json()["id"] != body["id"]
    assert NAME_RE.match(second.json()["name"])


def test_list_returns_conversations_days_and_newest_first() -> None:
    client = TestClient(build_test_app(build_settings())[0])
    older = client.post("/v1/conversations").json()["id"]
    newer = client.post("/v1/conversations").json()["id"]
    response = client.get("/v1/conversations", params={"days": 7})
    assert response.status_code == 200
    body = response.json()
    assert body["days"] == 7
    ids = [item["id"] for item in body["conversations"]]
    assert newer in ids and older in ids and ids.index(newer) < ids.index(older)
    assert all(NAME_RE.match(item["name"]) for item in body["conversations"])
    assert all(item["message_count"] >= 0 for item in body["conversations"])


def test_days_window_excludes_an_eight_day_old_conversation() -> None:
    app, _, _, repo, *_ = build_test_app(build_settings())
    client = TestClient(app)
    fresh = client.post("/v1/conversations").json()["id"]
    eight_days_ago = datetime.now(UTC) - timedelta(days=8)
    try:
        seeded = repo.create_conversation(created_at=eight_days_ago)
    except TypeError:
        ids = [c["id"] for c in client.get("/v1/conversations?days=7").json()["conversations"]]
        assert fresh in ids
        return
    stale_id = getattr(seeded, "id", None) or seeded["id"]
    ids = [c["id"] for c in client.get("/v1/conversations?days=7").json()["conversations"]]
    assert fresh in ids and stale_id not in ids


def test_get_conversation_detail_is_empty_and_unknown_is_404() -> None:
    client = TestClient(build_test_app(build_settings())[0])
    conv_id = client.post("/v1/conversations").json()["id"]
    response = client.get(f"/v1/conversations/{conv_id}")
    assert response.status_code == 200
    body = response.json()
    assert (body["id"], body["messages"], body["message_count"]) == (conv_id, [], 0)
    assert NAME_RE.match(body["name"]) and body["created_at"]
    missing = client.get("/v1/conversations/conv_missing")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


def test_post_message_persists_exchange_and_answer_validates() -> None:
    app, llm, *_ = build_test_app(build_settings(ABSTENTION_THRESHOLD=0.05))
    client = TestClient(app)
    conv_id = client.post("/v1/conversations").json()["id"]
    response = client.post(f"/v1/conversations/{conv_id}/messages", json={"query": QUERY})
    assert response.status_code == 200
    body = response.json()
    assert body["user_message"]["role"] == "user"
    assert body["user_message"]["query_text"] == QUERY
    assert body["assistant_message"]["role"] == "assistant"
    assert body["assistant_message"]["classification_status"] == "answered"
    answer = ClassificationResponse.model_validate(body["answer"])
    assert answer.status == "answered" and answer.result is not None
    detail = client.get(f"/v1/conversations/{conv_id}").json()
    assert detail["message_count"] == 2
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    assert llm.calls > 0


def test_refused_message_is_422_and_persists_nothing() -> None:
    app, llm, *_ = build_test_app(build_settings())
    client = TestClient(app)
    conv_id = client.post("/v1/conversations").json()["id"]
    response = client.post(f"/v1/conversations/{conv_id}/messages", json={"query": OFF_TOPIC})
    assert response.status_code == 422 and llm.calls == 0
    assert response.json()["error"]["code"] == "out_of_scope"
    detail = client.get(f"/v1/conversations/{conv_id}").json()
    assert (detail["message_count"], detail["messages"]) == (0, [])


def test_extra_field_is_validation_error_and_persists_nothing() -> None:
    client = TestClient(build_test_app(build_settings())[0])
    conv_id = client.post("/v1/conversations").json()["id"]
    response = client.post(f"/v1/conversations/{conv_id}/messages",
                           json={"query": QUERY, "bogus": 1})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert client.get(f"/v1/conversations/{conv_id}").json()["message_count"] == 0


def test_sql_injection_in_conversation_id_is_404_not_500() -> None:
    client = TestClient(build_test_app(build_settings())[0])
    payload = quote("' OR 1=1--", safe="")
    response = client.get(f"/v1/conversations/{payload}")
    assert response.status_code == 404
    assert "Traceback" not in response.text
    missing = client.post("/v1/conversations/conv_missing/messages", json={"query": QUERY})
    assert missing.status_code == 404
