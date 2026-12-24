"""Integration tests: /v1/health and /v1/health/ready through the real app."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from customs_rag.api.main import create_app
from customs_rag.shared.config import Settings, get_settings
from customs_rag.shared.dependencies import get_database_probe, get_redis_probe
from tests.conftest import build_settings


def _app_with(database: Callable, redis: Callable, settings: Settings | None = None):
    resolved = settings or build_settings()
    application = create_app(resolved)
    application.dependency_overrides[get_settings] = lambda: resolved
    application.dependency_overrides[get_database_probe] = lambda: database
    application.dependency_overrides[get_redis_probe] = lambda: redis
    return application


async def _ok() -> tuple[bool, str]:
    return True, "ok"


async def _db_down() -> tuple[bool, str]:
    return False, "OperationalError"


async def _redis_down() -> tuple[bool, str]:
    return False, "ConnectionError"


def test_liveness_returns_200_and_shape(client: TestClient) -> None:
    response = client.get("/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body == {
        "status": "healthy",
        "version": "0.1.0",
        "environment": "development",
    }


def test_liveness_touches_no_dependency(client: TestClient) -> None:
    def explode():
        raise AssertionError("liveness must not touch dependencies")

    application = _app_with(explode, explode)
    with TestClient(application) as test_client:
        assert test_client.get("/v1/health").status_code == 200


def test_readiness_ready_when_both_probes_pass(client: TestClient) -> None:
    response = client.get("/v1/health/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {
            "database": {"ok": True, "detail": "ok"},
            "redis": {"ok": True, "detail": "ok"},
        },
    }


@pytest.mark.parametrize(
    ("database", "redis", "failed_check"),
    [
        (_db_down, _ok, "database"),
        (_ok, _redis_down, "redis"),
        (_db_down, _redis_down, "database"),
    ],
)
def test_readiness_returns_503_when_a_dependency_is_down(
    database, redis, failed_check: str
) -> None:
    application = _app_with(database, redis)
    with TestClient(application) as test_client:
        response = test_client.get("/v1/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["checks"][failed_check]["ok"] is False
    assert body["checks"][failed_check]["detail"] != "ok"


def test_readiness_detail_is_a_short_label_not_a_url() -> None:
    async def _safe() -> tuple[bool, str]:
        return False, "OperationalError"

    application = _app_with(_safe, _ok)
    with TestClient(application) as test_client:
        body = test_client.get("/v1/health/ready").json()
    detail = body["checks"]["database"]["detail"]
    assert "://" not in detail
    assert "secret" not in detail


def test_unknown_route_is_404(client: TestClient) -> None:
    assert client.get("/v1/nope").status_code == 404


def test_wrong_method_is_405(client: TestClient) -> None:
    assert client.post("/v1/health").status_code == 405
