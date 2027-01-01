"""Step definitions for the classification smoke feature."""
# ruff: noqa: I001 - red phase: the modules imported here do not exist yet.
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pytest_bdd import given, scenarios, then, when

from customs_rag.classification.schemas import ClassificationResponse
from tests.conftest import build_settings
from tests.integration.test_classify_api import build_test_app

scenarios("../features/classify.feature")
PADDED_QUERY = "leche\u200b\u200b pol"  # 11 chars, 9 visible
MILK = "leche en polvo descremada para importar a México"
RECIPE = "dame la receta de la tarta de manzana"


@pytest.fixture
def ctx() -> dict:
    return {}


def _wire(ctx: dict, **settings_overrides) -> dict:
    app, llm, *_ = build_test_app(build_settings(**settings_overrides))
    ctx["client"] = TestClient(app)
    ctx["llm"] = llm
    return ctx


@given("the classification API is running with confident evidence", target_fixture="ctx")
def api_with_evidence(ctx: dict) -> dict:
    return _wire(ctx, ABSTENTION_THRESHOLD=0.05)


@given("the classification API is running with a high abstention threshold", target_fixture="ctx")
def api_with_high_threshold(ctx: dict) -> dict:
    return _wire(ctx, ABSTENTION_THRESHOLD=0.99)


@when('I classify "leche en polvo descremada para importar a México"')
def classify_milk(ctx: dict) -> None:
    ctx["response"] = ctx["client"].post("/v1/classify", json={"query": MILK})


@when('I classify "dame la receta de la tarta de manzana"')
def classify_recipe(ctx: dict) -> None:
    ctx["response"] = ctx["client"].post("/v1/classify", json={"query": RECIPE})


@when("I classify a padded query whose visible length is 9")
def classify_padded(ctx: dict) -> None:
    ctx["response"] = ctx["client"].post("/v1/classify", json={"query": PADDED_QUERY})


@then("the classify response status is 200")
def status_200(ctx: dict) -> None:
    assert ctx["response"].status_code == 200, ctx["response"].text


@then("the classify response status is 422")
def status_422(ctx: dict) -> None:
    assert ctx["response"].status_code == 422, ctx["response"].text


@then('the classification status is "answered" with a citation and a confidence band')
def answered_body(ctx: dict) -> None:
    body = ClassificationResponse.model_validate(ctx["response"].json())
    assert body.status == "answered" and body.abstained is False
    assert body.citations
    assert body.confidence is not None and body.confidence.band in {"high", "medium", "low"}
    assert body.review.endpoint == f"POST /v1/reviews/{body.request_id}"


@then('the error code is "query_too_short" with min_chars 10')
def error_too_short(ctx: dict) -> None:
    error = ctx["response"].json()["error"]
    assert error["code"] == "query_too_short"
    assert error["min_chars"] == 10


@then('the error code is "out_of_scope"')
def error_out_of_scope(ctx: dict) -> None:
    assert ctx["response"].json()["error"]["code"] == "out_of_scope"


@then("no LLM call was made")
def no_llm_calls(ctx: dict) -> None:
    assert ctx["llm"].calls == 0


@then('the classification status is "abstained" with band "insufficient" and no result')
def abstained_body(ctx: dict) -> None:
    body = ClassificationResponse.model_validate(ctx["response"].json())
    assert body.status == "abstained" and body.abstained is True
    assert body.result is None
    assert body.confidence is not None and body.confidence.band == "insufficient"
