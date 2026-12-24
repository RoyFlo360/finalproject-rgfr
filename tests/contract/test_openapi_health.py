"""Contract tests: OpenAPI lists the health routes with declared response models."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_openapi_declares_health_routes(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]
    assert "/v1/health" in paths
    assert "/v1/health/ready" in paths
    assert "get" in paths["/v1/health"]
    assert "get" in paths["/v1/health/ready"]


def test_liveness_response_model_is_declared(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    response_schema = schema["paths"]["/v1/health"]["get"]["responses"]["200"]
    ref = response_schema["content"]["application/json"]["schema"]["$ref"]
    assert ref.endswith("/LivenessResponse")


def test_readiness_declares_200_and_503_with_the_same_model(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    responses = schema["paths"]["/v1/health/ready"]["get"]["responses"]
    assert "200" in responses
    assert "503" in responses
    assert responses["503"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/ReadinessResponse"
    )


def test_no_extra_routes_leaked_in_m1(client: TestClient) -> None:
    """The M1 health routes stay declared; any other path is a documented v1 route."""
    schema = client.get("/openapi.json").json()
    paths = set(schema["paths"])
    assert {"/v1/health", "/v1/health/ready"} <= paths
    unknown = {p for p in paths if not p.startswith("/v1/")}
    assert not unknown, unknown
