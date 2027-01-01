"""Integration tests: GET /v1/rerank/status and startup prefetch (spec 027)."""

from __future__ import annotations

import threading

from fastapi.testclient import TestClient

from customs_rag.api.main import create_app
from customs_rag.retrieval.rerank import RerankerStatus
from customs_rag.shared.dependencies import get_reranker_status
from tests.conftest import build_settings

MODEL = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"


def test_rerank_status_endpoint_reports_download_progress() -> None:
    settings = build_settings()
    app = create_app(settings)
    status = RerankerStatus(
        state="downloading", model=MODEL, downloaded_bytes=50, total_bytes=200
    )
    app.dependency_overrides[get_reranker_status] = lambda: status
    client = TestClient(app)

    response = client.get("/v1/rerank/status")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "enabled": True,
        "model": MODEL,
        "state": "downloading",
        "progress": 0.25,
        "downloaded_bytes": 50,
        "total_bytes": 200,
        "detail": "",
    }


def test_rerank_status_endpoint_reports_ready_without_progress() -> None:
    settings = build_settings()
    app = create_app(settings)
    app.dependency_overrides[get_reranker_status] = lambda: RerankerStatus(
        state="ready", model=MODEL
    )
    client = TestClient(app)

    body = client.get("/v1/rerank/status").json()

    assert body["state"] == "ready"
    assert body["progress"] is None
    assert body["enabled"] is True


def _app_with_fake_reranker(monkeypatch, settings):
    started = threading.Event()
    calls: list[str] = []

    class _FakeReranker:
        name = "fake"

        def prefetch(self) -> None:
            calls.append("prefetch")
            started.set()

    monkeypatch.setattr(
        "customs_rag.shared.dependencies.get_reranker", lambda: _FakeReranker()
    )
    return create_app(settings), calls, started


def test_startup_prefetches_the_reranker_when_enabled(monkeypatch) -> None:
    settings = build_settings(
        LLM_FAKE=False, AUTO_INGEST_ON_START=False, RERANK_ENABLED=True
    )
    app, calls, started = _app_with_fake_reranker(monkeypatch, settings)

    with TestClient(app) as client:
        assert started.wait(timeout=2.0), "prefetch task did not start"
        assert client.get("/v1/health").status_code == 200

    assert calls == ["prefetch"]


def test_startup_skips_prefetch_under_the_fake_llm(monkeypatch) -> None:
    settings = build_settings(AUTO_INGEST_ON_START=False, RERANK_ENABLED=True)
    app, calls, _ = _app_with_fake_reranker(monkeypatch, settings)

    with TestClient(app) as client:
        assert client.get("/v1/health").status_code == 200

    assert calls == []


def test_startup_skips_prefetch_when_rerank_is_disabled(monkeypatch) -> None:
    settings = build_settings(
        LLM_FAKE=False, AUTO_INGEST_ON_START=False, RERANK_ENABLED=False
    )
    app, calls, _ = _app_with_fake_reranker(monkeypatch, settings)

    with TestClient(app) as client:
        assert client.get("/v1/health").status_code == 200

    assert calls == []
