"""Contract tests: every documented v1 route is declared in the OpenAPI schema."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from customs_rag.api.main import create_app
from tests.conftest import build_settings

DOCUMENTED_ROUTES: tuple[tuple[str, str], ...] = (
    ("get", "/v1/health"),
    ("get", "/v1/health/ready"),
    ("post", "/v1/classify"),
    ("post", "/v1/conversations"),
    ("get", "/v1/conversations"),
    ("get", "/v1/conversations/{conversation_id}"),
    ("post", "/v1/conversations/{conversation_id}/messages"),
    ("post", "/v1/ingest"),
    ("get", "/v1/ingest"),
    ("get", "/v1/ingest/{run_id}"),
    ("get", "/v1/snapshot"),
    ("get", "/v1/chunks/{chunk_id}"),
    ("get", "/v1/trace/{trace_id}"),
    ("post", "/v1/reviews/{request_id}"),
    ("get", "/v1/usage"),
    ("get", "/v1/metrics"),
    ("get", "/v1/rerank/status"),
)

VALIDATED_BODY_ROUTES: tuple[tuple[str, str], ...] = (
    ("post", "/v1/classify"),
    ("post", "/v1/conversations/{conversation_id}/messages"),
    ("post", "/v1/ingest"),
    ("post", "/v1/reviews/{request_id}"),
)

REQUIRED_COMPONENT_SCHEMAS: tuple[str, ...] = (
    "ClassificationResponse",
    "ConversationDetail",
    "IngestReport",
    "SnapshotSummary",
    "ReviewRecord",
    "TraceResponse",
    "ChunkResponse",
)

HTTP_METHODS = ("get", "post", "put", "patch", "delete")


@pytest.fixture(scope="module")
def schema() -> dict[str, Any]:
    app = create_app(build_settings())
    with TestClient(app) as client:
        response = client.get("/openapi.json")
    assert response.status_code == 200
    return response.json()


def _operation(schema: dict[str, Any], method: str, path: str) -> dict[str, Any]:
    paths = schema["paths"]
    assert path in paths, f"{path} is missing from the OpenAPI paths"
    assert method in paths[path], f"{method.upper()} {path} is not declared"
    return paths[path][method]


@pytest.mark.parametrize(("method", "path"), DOCUMENTED_ROUTES)
def test_documented_route_is_declared(
    schema: dict[str, Any], method: str, path: str
) -> None:
    _operation(schema, method, path)


@pytest.mark.parametrize(("method", "path"), DOCUMENTED_ROUTES)
def test_documented_operation_declares_a_json_success_response(
    schema: dict[str, Any], method: str, path: str
) -> None:
    responses = _operation(schema, method, path).get("responses", {})
    success = [code for code in ("200", "201") if code in responses]
    assert success, f"{method.upper()} {path} declares neither 200 nor 201"
    content = responses[success[0]].get("content", {})
    assert "application/json" in content, (
        f"{method.upper()} {path} has no application/json content on its success response"
    )


def test_every_operation_declares_a_json_success_response(schema: dict[str, Any]) -> None:
    problems: list[str] = []
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            if method not in HTTP_METHODS:
                continue
            responses = operation.get("responses", {})
            success = [code for code in ("200", "201") if code in responses]
            if not success:
                problems.append(f"{method.upper()} {path}: no 200/201 response")
                continue
            content = responses[success[0]].get("content", {})
            if "application/json" not in content:
                problems.append(f"{method.upper()} {path}: no application/json content")
    assert not problems, "; ".join(problems)


def test_classify_200_response_model_is_classification_response(schema: dict[str, Any]) -> None:
    ref = _operation(schema, "post", "/v1/classify")["responses"]["200"]["content"][
        "application/json"
    ]["schema"]["$ref"]
    assert ref.endswith("/ClassificationResponse"), ref


@pytest.mark.parametrize(("method", "path"), VALIDATED_BODY_ROUTES)
def test_operation_declares_a_422_response(
    schema: dict[str, Any], method: str, path: str
) -> None:
    responses = _operation(schema, method, path)["responses"]
    assert "422" in responses, f"{method.upper()} {path} does not declare a 422 response"


def test_components_include_the_documented_schemas(schema: dict[str, Any]) -> None:
    components = set(schema.get("components", {}).get("schemas", {}))
    missing = sorted(name for name in REQUIRED_COMPONENT_SCHEMAS if name not in components)
    assert not missing, "missing component schemas: " + ", ".join(missing)


def test_health_routes_still_present(schema: dict[str, Any]) -> None:
    """M1 regression: the liveness and readiness routes survive every router addition."""
    assert "get" in schema["paths"].get("/v1/health", {})
    assert "get" in schema["paths"].get("/v1/health/ready", {})
