"""Unit tests: prompt rendering, StrictUndefined, missing prompts, version labels."""

from __future__ import annotations

import pytest
from jinja2 import UndefinedError

from customs_rag.shared.config import Settings
from customs_rag.shared.prompt_loader import PromptNotFoundError, prompt_version, render


def test_scope_gate_system_renders() -> None:
    text = render("scope_gate", "v1", "system")
    assert "in_scope" in text
    assert "reason_code" in text


def test_scope_gate_user_renders_the_query() -> None:
    text = render("scope_gate", "v1", "user", query="leche en polvo descremada")
    assert "leche en polvo descremada" in text


def test_scope_gate_v2_system_lists_prompt_injection_reason() -> None:
    text = render("scope_gate", "v2", "system")
    assert "in_scope" in text
    assert "reason_code" in text
    assert "prompt_injection" in text


def test_scope_gate_v2_user_renders_the_query() -> None:
    text = render("scope_gate", "v2", "user", query="leche en polvo descremada")
    assert "leche en polvo descremada" in text


def test_scope_gate_v1_stays_unchanged_without_prompt_injection() -> None:
    text = render("scope_gate", "v1", "system")
    assert "product_classification" in text
    assert "prompt_injection" not in text


def test_query_reformulation_system_renders() -> None:
    text = render("query_reformulation", "v1", "system")
    assert "search_query" in text
    assert "variants" in text


def test_query_reformulation_user_renders_all_variables() -> None:
    text = render(
        "query_reformulation",
        "v1",
        "user",
        query="leche en polvo para importar",
        normalized_terms=["leche en polvo", "descremada"],
        rate_question=False,
    )
    assert "leche en polvo para importar" in text
    assert "leche en polvo, descremada" in text
    assert "¿Parece pregunta de aranceles?" in text


def test_classification_system_renders() -> None:
    text = render("classification", "v1", "system")
    assert "chosen_chunk_id" in text
    assert "evidence_chunk_ids" in text


def test_classification_user_renders_the_evidence_chunks() -> None:
    chunks = [
        {
            "chunk_id": "chunk_node_04021001",
            "kind": "tariff_node",
            "level": "fraccion8",
            "code": "04021001",
            "text": "Fracción 0402.10.01: Leche en polvo o en pastillas.",
        }
    ]
    text = render(
        "classification",
        "v1",
        "user",
        query="leche en polvo descremada",
        search_query="Leche en polvo o en pastillas descremada",
        chunks=chunks,
    )
    assert "chunk_node_04021001" in text
    assert "Fracción 0402.10.01: Leche en polvo o en pastillas." in text
    assert "Leche en polvo o en pastillas descremada" in text


def test_classification_user_handles_missing_level_and_code() -> None:
    chunks = [
        {
            "chunk_id": "chunk_doc_abc123def456_0",
            "kind": "uploaded_doc",
            "level": None,
            "code": None,
            "text": "Notas de importación de leche en polvo.",
        }
    ]
    text = render(
        "classification",
        "v1",
        "user",
        query="consulta de prueba larga",
        search_query="consulta de prueba larga",
        chunks=chunks,
    )
    assert "chunk_doc_abc123def456_0" in text
    assert "n/a" in text


def test_missing_variable_raises_strict_undefined() -> None:
    with pytest.raises(UndefinedError):
        render("scope_gate", "v1", "user")
    with pytest.raises(UndefinedError):
        render("query_reformulation", "v1", "user", query="leche en polvo")
    with pytest.raises(UndefinedError):
        render("classification", "v1", "user", query="leche en polvo")


def test_missing_prompt_raises_prompt_not_found() -> None:
    with pytest.raises(PromptNotFoundError):
        render("no_such_use_case", "v1", "system")


def test_prompt_version_label() -> None:
    assert prompt_version("classification", "v1") == "classification-v1"
    assert prompt_version("scope_gate", "v1") == "scope_gate-v1"


def test_classification_prompt_version_setting_is_classify_v1() -> None:
    assert Settings(_env_file=None).PROMPT_VERSION == "classify-v1"


def test_render_twice_returns_identical_text() -> None:
    first = render("scope_gate", "v1", "user", query="leche en polvo descremada")
    second = render("scope_gate", "v1", "user", query="leche en polvo descremada")
    assert first
    assert first == second


def test_prompts_keep_spanish_copy_encoding() -> None:
    text = render("scope_gate", "v1", "system")
    assert "clasificación" in text
    assert "Última Reforma" not in text
