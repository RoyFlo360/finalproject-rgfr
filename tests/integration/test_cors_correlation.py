"""Integration tests: CORS allow-list and correlation headers."""

from __future__ import annotations

from fastapi.testclient import TestClient

from customs_rag.api.main import create_app
from customs_rag.shared.config import get_settings
from customs_rag.shared.dependencies import get_database_probe, get_redis_probe
from tests.conftest import build_settings


def _client(**settings_overrides) -> TestClient:
    settings = build_settings(**settings_overrides)
    application = create_app(settings)
    application.dependency_overrides[get_settings] = lambda: settings
    application.dependency_overrides[get_database_probe] = lambda: _ok
    application.dependency_overrides[get_redis_probe] = lambda: _ok
    return TestClient(application)


async def _ok() -> tuple[bool, str]:
    return True, "ok"


def test_allowed_origin_gets_cors_header() -> None:
    with _client(CORS_ALLOWED_ORIGINS="http://localhost:8501") as client:
        response = client.get("/v1/health", headers={"Origin": "http://localhost:8501"})
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:8501"


def test_unknown_origin_gets_no_cors_header() -> None:
    with _client(CORS_ALLOWED_ORIGINS="http://localhost:8501") as client:
        response = client.get("/v1/health", headers={"Origin": "http://evil.example"})
    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


def test_preflight_allows_only_documented_methods_and_headers() -> None:
    with _client(CORS_ALLOWED_ORIGINS="http://localhost:8501") as client:
        response = client.options(
            "/v1/health",
            headers={
                "Origin": "http://localhost:8501",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type, idempotency-key",
            },
        )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:8501"
    allowed_methods = response.headers["access-control-allow-methods"]
    assert "GET" in allowed_methods and "POST" in allowed_methods
    assert "DELETE" not in allowed_methods
    allowed_headers = response.headers["access-control-allow-headers"].lower()
    assert "content-type" in allowed_headers
    assert "idempotency-key" in allowed_headers
    assert "access-control-allow-credentials" not in response.headers


def test_every_response_carries_correlation_headers(client: TestClient) -> None:
    response = client.get("/v1/health")
    request_id = response.headers.get("X-Request-Id")
    trace_id = response.headers.get("X-Trace-Id")
    assert request_id and request_id.startswith("req_")
    assert trace_id and trace_id.startswith("tr_")


def test_correlation_headers_are_unique_per_request(client: TestClient) -> None:
    first = client.get("/v1/health").headers["X-Request-Id"]
    second = client.get("/v1/health").headers["X-Request-Id"]
    assert first != second
