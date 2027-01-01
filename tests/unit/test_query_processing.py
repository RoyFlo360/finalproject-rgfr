"""Unit tests: query processing (normalization, length, scope gate, reformulation)."""

from __future__ import annotations

import pytest

from customs_rag.classification.fakes import FakeLLMClient
from customs_rag.classification.query_processing import QueryProcessingResult, process_query
from customs_rag.classification.scope_gate import ScopeGate
from customs_rag.shared.exceptions import OutOfScopeError, QueryTooShortError
from tests.conftest import build_settings

LEXICON = frozenset({"leche", "polvo", "descremada", "manzana", "tarta"})

SCRIPTED_REFORMULATION = {
    "search_query": "leche en polvo descremada",
    "variants": ["leche en polvo", "leche descremada"],
    "extracted": {
        "product_terms": ["leche en polvo"],
        "presentation": "polvo",
        "missing_facets": ["material"],
    },
    "confidence": 0.85,
}


def _run(llm: FakeLLMClient, query: str, **overrides) -> QueryProcessingResult:
    settings = build_settings(**overrides)
    scope_gate = ScopeGate(llm, settings)
    return process_query(query, llm=llm, scope_gate=scope_gate, settings=settings, lexicon=LEXICON)


@pytest.mark.parametrize("query", ["hola", "leche pol", "a\u200b b c d e"])
def test_fewer_than_ten_visible_chars_raises_before_any_llm_call(query: str) -> None:
    llm = FakeLLMClient()
    with pytest.raises(QueryTooShortError) as excinfo:
        _run(llm, query)
    assert excinfo.value.min_chars == 10
    assert llm.calls == 0


def test_ten_visible_chars_is_accepted() -> None:
    llm = FakeLLMClient()
    result = _run(llm, "  leche poli  ")
    assert result.normalized == "leche poli"
    assert result.visible_len == 10
    assert result.gate.in_scope is True


def test_off_topic_query_raises_out_of_scope_with_zero_llm_calls() -> None:
    llm = FakeLLMClient()
    with pytest.raises(OutOfScopeError) as excinfo:
        _run(llm, "dame la receta de tacos")
    assert excinfo.value.reason_code
    assert llm.calls == 0


def test_happy_path_uses_llm_reformulation() -> None:
    llm = FakeLLMClient(script={"query_reformulation": SCRIPTED_REFORMULATION})
    result = _run(llm, "leche en polvo descremada")
    assert isinstance(result, QueryProcessingResult)
    assert result.gate.in_scope is True
    assert result.query_info.source == "llm"
    assert result.query_info.text == "leche en polvo descremada"
    assert result.query_info.reformulated == "leche en polvo descremada"
    assert result.query_info.variants == ["leche en polvo", "leche descremada"]
    assert result.query_info.extracted is not None
    assert result.query_info.extracted.presentation == "polvo"
    assert result.query_info.confidence == pytest.approx(0.85)
    assert result.query_info.reformulation_model
    assert llm.reformulate_calls == 1


def test_default_fake_reformulation_is_used_without_script() -> None:
    llm = FakeLLMClient()
    result = _run(llm, "leche en polvo descremada")
    assert result.query_info.source == "llm"
    assert result.query_info.reformulated
    assert isinstance(result.query_info.variants, list)
    assert result.query_info.extracted is not None


def test_llm_failure_falls_back_to_normalized_text() -> None:
    llm = FakeLLMClient(raise_on={"query_reformulation"})
    result = _run(llm, "  leche   en polvo descremada ")
    assert result.normalized == "leche en polvo descremada"
    assert result.query_info.source == "fallback"
    assert result.query_info.reformulated == "leche en polvo descremada"
    assert result.query_info.confidence <= 0.5
    assert llm.reformulate_calls == 1


def test_hinted_tariff_code_is_extracted_as_digits() -> None:
    llm = FakeLLMClient()
    result = _run(llm, "clasifica leche 0402.10.01")
    assert "04021001" in result.hinted_codes


def test_rate_question_is_detected() -> None:
    llm = FakeLLMClient()
    result = _run(llm, "que fracciones estan exentas de IGI")
    assert result.rate_question is True


def test_plain_product_query_is_not_a_rate_question() -> None:
    llm = FakeLLMClient()
    result = _run(llm, "leche en polvo descremada")
    assert result.rate_question is False
    assert result.hinted_codes == []


def test_reformulation_leaves_token_headroom_for_truncation() -> None:
    # 512 cut the reformulation JSON mid-string (finish_reason=length ->
    # ValidationError -> silent fallback) on the real provider; keep >= 1024.
    llm = FakeLLMClient()
    _run(llm, "leche en polvo descremada")
    assert llm.last_max_tokens["query_reformulation"] >= 1024


def test_reformulation_stays_capped_at_1024_with_the_3000_default() -> None:
    llm = FakeLLMClient()
    _run(llm, "leche en polvo descremada")
    assert llm.last_max_tokens["query_reformulation"] == 1024
