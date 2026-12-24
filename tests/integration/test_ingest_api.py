"""Integration tests: /v1/ingest upload, run lookup and run listing."""
# ruff: noqa: I001 - red phase: the modules imported here do not exist yet.
from __future__ import annotations

from fastapi.testclient import TestClient

from customs_rag.api.main import create_app
from customs_rag.corpus.schemas import IngestReport
from customs_rag.shared.config import get_settings
from customs_rag.shared.dependencies import get_corpus_store, get_ingestion_service
from tests.conftest import build_settings

REPORT = IngestReport(run_id="run_1", status="completed", mode="append", rows=3, chunks=148,
                      duration_ms=10, stages=[])


class _FakeIngestion:
    """IngestionService double: records calls and returns a fixed IngestReport."""

    def __init__(self, report: IngestReport = REPORT) -> None:
        self.report = report
        self.uploads: list[tuple[list, str]] = []
        self.snapshots: list[tuple[str, str]] = []

    def run_upload(self, files, *, mode="append"):
        self.uploads.append((list(files), mode))
        return self.report

    def run_snapshot(self, source, *, mode="replace", manifest_path=None):
        self.snapshots.append((str(source), mode))
        return self.report


class _IngestStore:
    """ChunkStore double exposing only the read helpers the ingest router uses."""

    def __init__(self, runs: dict | None = None) -> None:
        self._runs = dict(runs or {})

    def get_run(self, run_id: str):
        return self._runs.get(run_id)

    def list_runs(self, limit: int = 20):
        rows = list(self._runs.values())[:limit]
        keys = ("mode", "status", "rows", "chunks", "duration_ms")
        return [{"id": row.get("run_id", row.get("id")),
                 **{key: row[key] for key in keys if key in row}} for row in rows]


def build_test_app(settings, *, ingestion=None, store=None):
    """App with fake ingestion service and fake store; returns (app, ingestion, store)."""
    ingestion = _FakeIngestion() if ingestion is None else ingestion
    store = _IngestStore() if store is None else store
    app = create_app(settings)
    for factory, value in ((get_settings, settings), (get_ingestion_service, ingestion),
                           (get_corpus_store, store)):
        app.dependency_overrides[factory] = lambda value=value: value
    return app, ingestion, store


def _txt(name: str = "notas.txt", content: bytes = b"contenido de prueba"):
    return {"files": (name, content, "text/plain")}


def test_upload_txt_returns_201_with_final_report() -> None:
    app, ingestion, _ = build_test_app(build_settings())
    response = TestClient(app).post("/v1/ingest", files=_txt(), data={"mode": "append"})
    assert response.status_code == 201
    body = response.json()
    assert (body["run_id"], body["status"], body["mode"]) == ("run_1", "completed", "append")
    assert (body["rows"], body["chunks"]) == (3, 148)
    assert len(ingestion.uploads) == 1
    files, mode = ingestion.uploads[0]
    assert mode == "append"
    assert getattr(files[0], "filename", None) == "notas.txt"


def test_upload_default_mode_is_append() -> None:
    app, ingestion, _ = build_test_app(build_settings())
    response = TestClient(app).post("/v1/ingest", files=_txt())
    assert response.status_code == 201
    assert ingestion.uploads[0][1] == "append"


def test_unsupported_extension_is_422_unsupported_file() -> None:
    app, ingestion, _ = build_test_app(build_settings())
    files = {"files": ("virus.exe", b"MZ", "application/octet-stream")}
    response = TestClient(app).post("/v1/ingest", files=files, data={"mode": "append"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unsupported_file"
    assert ingestion.uploads == []


def test_duckdb_upload_routes_to_run_snapshot() -> None:
    app, ingestion, _ = build_test_app(build_settings())
    files = {"files": ("arancel_mx.duckdb", b"not-a-real-db", "application/octet-stream")}
    response = TestClient(app).post("/v1/ingest", files=files, data={"mode": "replace"})
    assert response.status_code == 201
    assert len(ingestion.snapshots) == 1
    assert ingestion.snapshots[0][1] == "replace"


def test_oversized_upload_is_rejected() -> None:
    app, ingestion, _ = build_test_app(build_settings(INGEST_MAX_FILE_MB=1))
    files = {"files": ("grande.txt", b"x" * (2 * 1024 * 1024), "text/plain")}
    response = TestClient(app).post("/v1/ingest", files=files, data={"mode": "append"})
    assert response.status_code in (413, 422)
    assert ingestion.uploads == []


def test_get_run_returns_report_and_unknown_is_404() -> None:
    store = _IngestStore(runs={"run_1": REPORT.model_dump()})
    app, _, _ = build_test_app(build_settings(), store=store)
    client = TestClient(app)
    found = client.get("/v1/ingest/run_1")
    assert found.status_code == 200
    assert found.json()["run_id"] == "run_1" and found.json()["status"] == "completed"
    missing = client.get("/v1/ingest/nope")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


def test_list_runs_returns_runs_list_and_rejects_wrong_method() -> None:
    store = _IngestStore(runs={"run_1": REPORT.model_dump()})
    app, _, _ = build_test_app(build_settings(), store=store)
    client = TestClient(app)
    response = client.get("/v1/ingest", params={"limit": 5})
    assert response.status_code == 200
    body = response.json()
    assert isinstance(body["runs"], list) and body["runs"]
    assert body["runs"][0]["id"] == "run_1"
    assert client.put("/v1/ingest").status_code == 405


def test_failed_run_is_still_200_with_failed_status() -> None:
    failed = REPORT.model_copy(update={"status": "failed", "error": "boom"})
    store = _IngestStore(runs={"run_1": failed.model_dump()})
    app, _, _ = build_test_app(build_settings(), store=store)
    response = TestClient(app).get("/v1/ingest/run_1")
    assert response.status_code == 200
    assert response.json()["status"] == "failed"
