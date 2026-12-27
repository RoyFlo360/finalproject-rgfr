"""Unit tests: FakeLLMClient deterministic behaviour, counters, scripts and errors."""

from __future__ import annotations

import pytest

from customs_rag.classification.fakes import FakeLLMClient
from customs_rag.classification.ports import LLMResult
from customs_rag.shared.exceptions import LLMUnavailableError

SCOPE_SCHEMA = {"type": "object", "properties": {"in_scope": {"type": "boolean"}}}


def _call(
    llm: FakeLLMClient, schema_name: str, user: str = "leche en polvo descremada"
) -> LLMResult:
    return llm.call_structured(
        system="sistema",
        user=user,
        schema=SCOPE_SCHEMA,
        schema_name=schema_name,
        max_tokens=256,
    )


def test_default_scope_gate_is_in_scope() -> None:
    llm = FakeLLMClient()
    content = _call(llm, "scope_gate").content
    assert content["in_scope"] is True
    assert content["reason_code"] == "product_classification"


def test_script_overrides_the_default_payload() -> None:
    llm = FakeLLMClient(script={"scope_gate": {"in_scope": False, "reason_code": "recipe"}})
    content = _call(llm, "scope_gate").content
    assert content == {"in_scope": False, "reason_code": "recipe"}


def test_default_result_metadata_is_fake() -> None:
    llm = FakeLLMClient()
    result = _call(llm, "scope_gate", user="texto de prueba")
    assert isinstance(result, LLMResult)
    assert result.model == "fake-llm"
    assert result.cost_usd == 0.0
    assert result.fallback_used is False
    assert result.tokens_in > 0
    assert result.tokens_out >= 0


def test_counters_increment_per_schema() -> None:
    llm = FakeLLMClient()
    assert (llm.calls, llm.scope_calls, llm.reformulate_calls, llm.classify_calls) == (0, 0, 0, 0)
    _call(llm, "scope_gate")
    _call(llm, "query_reformulation", user="leche en polvo descremada")
    _call(llm, "classification", user="Evidencia: [chunk_node_04021001] Leche en polvo.")
    assert llm.calls == 3
    assert llm.scope_calls == 1
    assert llm.reformulate_calls == 1
    assert llm.classify_calls == 1
    assert len(llm.last_prompts) == 3
    assert llm.last_prompts[0][0] == "sistema"


@pytest.mark.parametrize("schema_name", ["scope_gate", "query_reformulation", "classification"])
def test_raise_on_raises_llm_unavailable(schema_name: str) -> None:
    llm = FakeLLMClient(raise_on={schema_name})
    with pytest.raises(LLMUnavailableError):
        _call(llm, schema_name)


def test_raise_on_only_affects_the_configured_schema() -> None:
    llm = FakeLLMClient(raise_on={"scope_gate"})
    result = _call(llm, "query_reformulation", user="leche en polvo descremada")
    assert result.content["search_query"]


def test_default_classification_parses_chunk_ids_and_cites_first() -> None:
    llm = FakeLLMClient()
    user = (
        "Evidencia recuperada (usa estos chunk_id exactos):\n"
        "[chunk_node_04021001] (tariff_node, fraccion8, 04021001) Leche en polvo o en pastillas.\n"
        "[chunk_note_04_1] (national_note, n/a, n/a) Nota nacional 1 del capitulo 04.\n"
    )
    content = _call(llm, "classification", user=user).content
    assert content["chosen_chunk_id"] == "chunk_node_04021001"
    assert len(content["steps"]) == 1
    assert content["steps"][0]["evidence_chunk_ids"] == ["chunk_node_04021001"]
    assert content["steps"][0]["claim"]
    assert content["summary"] == "Sugerencia basada en la evidencia recuperada."
    assert content["missing_evidence"] == []


def test_classification_without_chunk_ids_has_no_chosen_chunk() -> None:
    llm = FakeLLMClient()
    content = _call(llm, "classification", user="sin evidencia").content
    assert content.get("chosen_chunk_id") in (None, "")
    assert content.get("steps", []) == []


def test_default_reformulation_echoes_the_query() -> None:
    llm = FakeLLMClient()
    content = _call(llm, "query_reformulation", user="leche en polvo descremada").content
    assert isinstance(content["search_query"], str) and "leche" in content["search_query"]
    assert content["confidence"] == pytest.approx(0.8)
    assert isinstance(content["variants"], list)
    assert isinstance(content["extracted"], dict)


def test_reformulation_extracted_is_a_dict() -> None:
    llm = FakeLLMClient()
    content = _call(llm, "query_reformulation", user="leche en polvo descremada").content
    assert isinstance(content["extracted"], dict)
    assert all(isinstance(k, str) for k in content["extracted"])


def test_call_structured_accepts_optional_protocol_arguments() -> None:
    llm = FakeLLMClient()
    result = llm.call_structured(
        system="sistema",
        user="leche en polvo descremada",
        schema=SCOPE_SCHEMA,
        schema_name="scope_gate",
        max_tokens=16,
        temperature=0.0,
        timeout=2.0,
    )
    assert result.content["in_scope"] is True
    assert result.model == "fake-llm"


def test_call_structured_requires_the_pinned_keyword_arguments() -> None:
    llm = FakeLLMClient()
    with pytest.raises(TypeError):
        llm.call_structured(schema_name="scope_gate")  # type: ignore[call-arg]
