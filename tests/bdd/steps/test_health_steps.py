"""Step definitions for the health smoke feature."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pytest_bdd import given, scenarios, then, when

from customs_rag.api.main import create_app
from customs_rag.shared.config import get_settings
from customs_rag.shared.dependencies import get_database_probe, get_redis_probe
from tests.conftest import build_settings, probe_db_down, probe_ok, probe_redis_down

scenarios("../features/health.feature")


@pytest.fixture
def ctx() -> dict:
    return {}


def _client(database_probe, redis_probe) -> TestClient:
    settings = build_settings()
    application = create_app(settings)
    application.dependency_overrides[get_settings] = lambda: settings
    application.dependency_overrides[get_database_probe] = lambda: database_probe
    application.dependency_overrides[get_redis_probe] = lambda: redis_probe
    return TestClient(application)


@given("the API is running", target_fixture="ctx")
def api_running(ctx: dict) -> dict:
    ctx["client"] = _client(probe_ok, probe_ok)
    return ctx


@given("the API is running with healthy dependencies", target_fixture="ctx")
def api_healthy(ctx: dict) -> dict:
    ctx["client"] = _client(probe_ok, probe_ok)
    return ctx


@given("the API is running with a failing database probe", target_fixture="ctx")
def api_db_down(ctx: dict) -> dict:
    ctx["client"] = _client(probe_db_down, probe_ok)
    return ctx


@given("the API is running with a failing redis probe", target_fixture="ctx")
def api_redis_down(ctx: dict) -> dict:
    ctx["client"] = _client(probe_ok, probe_redis_down)
    return ctx


@when("I request the liveness probe")
def request_liveness(ctx: dict) -> None:
    ctx["response"] = ctx["client"].get("/v1/health")


@when("I request the readiness probe")
def request_readiness(ctx: dict) -> None:
    ctx["response"] = ctx["client"].get("/v1/health/ready")


@then("the response status is 200")
def status_200(ctx: dict) -> None:
    assert ctx["response"].status_code == 200


@then("the response status is 503")
def status_503(ctx: dict) -> None:
    assert ctx["response"].status_code == 503


@then('the health body reports status "healthy" and environment "development"')
def health_body(ctx: dict) -> None:
    body = ctx["response"].json()
    assert body["status"] == "healthy"
    assert body["environment"] == "development"


@then('the readiness body reports status "ready"')
def readiness_ready(ctx: dict) -> None:
    assert ctx["response"].json()["status"] == "ready"


@then("the readiness body reports database as not ok")
def database_not_ok(ctx: dict) -> None:
    assert ctx["response"].json()["checks"]["database"]["ok"] is False


@then("the readiness body reports redis as not ok")
def redis_not_ok(ctx: dict) -> None:
    assert ctx["response"].json()["checks"]["redis"]["ok"] is False
