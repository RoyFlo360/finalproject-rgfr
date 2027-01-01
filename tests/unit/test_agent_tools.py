"""Unit tests: agent settings bounds and the read-only tool registry (spec 023)."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from customs_rag.classification.tools import TOOL_NAMES, WHY_CODES, ToolRegistry
from customs_rag.retrieval.ports import RetrievalResult, ScoredChunk
from customs_rag.shared.config import Settings
from tests.conftest import build_settings


class _Reader:
    """Minimal CorpusReader stub with call counters."""

    def __init__(self, rows: dict[str, dict[str, Any]] | None = None) -> None:
        self.rows = dict(rows or {})
        self.noms: list[dict[str, Any]] = []
        self.notes: list[dict[str, Any]] = []
        self.calls: list[str] = []

    def get_chunk(self, chunk_id: str) -> dict[str, Any] | None:
        self.calls.append(chunk_id)
        return self.rows.get(chunk_id)

    def nom_chunks_for_code(self, code: str, limit: int = 10) -> list[dict[str, Any]]:
        return self.noms[:limit]

    def national_note_chunks(self, chapter: str, limit: int = 10) -> list[dict[str, Any]]:
        return self.notes[:limit]


class _Retrieval:
    def __init__(self, candidates: list[ScoredChunk] | None = None, *, raises: bool = False) -> None:
        self.candidates = list(candidates or [])
        self.raises = raises
        self.calls: list[dict[str, Any]] = []

    def search(self, query: str, *, variants=None, top_k=None, rate_filter=None) -> RetrievalResult:
        self.calls.append({"query": query, "top_k": top_k})
        if self.raises:
            raise RuntimeError("searcher down")
        return RetrievalResult(candidates=self.candidates[: top_k or len(self.candidates)])


def _row(chunk_id: str, kind: str = "tariff_node", **metadata: Any) -> dict[str, Any]:
    meta = {"chunk_id": chunk_id, "kind": kind, **metadata}
    return {
        "chunk_id": chunk_id,
        "document_id": f"doc_{chunk_id}",
        "text": f"Texto de {chunk_id}",
        "token_count": 3,
        "metadata": meta,
    }


def _registry(reader: _Reader | None = None, retrieval: _Retrieval | None = None, **settings: Any):
    config = build_settings(**settings)
    return ToolRegistry(retrieval or _Retrieval(), reader or _Reader(), config), config


# --- settings ---------------------------------------------------------------


def test_agent_settings_defaults_are_pinned() -> None:
    settings = Settings(_env_file=None)
    assert settings.AGENT_ENABLED is False
    assert settings.AGENT_MAX_STEPS == 6
    assert settings.AGENT_MAX_TOOL_CALLS == 6
    assert settings.AGENT_TIMEOUT_SECONDS == 60.0
    assert settings.AGENT_MAX_COST_USD == 0.06
    assert settings.AGENT_TOOL_TOP_K == 8
    assert settings.AGENT_TOOL_RESULT_MAX_CHARS == 6000
    assert settings.AGENT_MAX_ARGUMENT_CHARS == 300
    assert settings.AGENT_STEP_MAX_TOKENS == 3000


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("AGENT_MAX_STEPS", 0),
        ("AGENT_MAX_STEPS", -1),
        ("AGENT_MAX_STEPS", 9),
        ("AGENT_MAX_TOOL_CALLS", 0),
        ("AGENT_MAX_TOOL_CALLS", 13),
        ("AGENT_TIMEOUT_SECONDS", 0.5),
        ("AGENT_TIMEOUT_SECONDS", 61.0),
        ("AGENT_MAX_COST_USD", 0.0005),
        ("AGENT_MAX_COST_USD", 0.2),
        ("AGENT_TOOL_TOP_K", 0),
        ("AGENT_TOOL_TOP_K", 11),
        ("AGENT_TOOL_RESULT_MAX_CHARS", 199),
        ("AGENT_TOOL_RESULT_MAX_CHARS", 8001),
        ("AGENT_MAX_ARGUMENT_CHARS", 19),
        ("AGENT_MAX_ARGUMENT_CHARS", 501),
        ("AGENT_STEP_MAX_TOKENS", 99),
        ("AGENT_STEP_MAX_TOKENS", 4001),
    ],
)
def test_agent_settings_reject_out_of_range_values(field: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: value})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("AGENT_MAX_STEPS", 1),
        ("AGENT_MAX_STEPS", 8),
        ("AGENT_MAX_TOOL_CALLS", 1),
        ("AGENT_MAX_TOOL_CALLS", 12),
        ("AGENT_TIMEOUT_SECONDS", 1.0),
        ("AGENT_TIMEOUT_SECONDS", 60.0),
        ("AGENT_MAX_COST_USD", 0.001),
        ("AGENT_MAX_COST_USD", 0.10),
        ("AGENT_TOOL_TOP_K", 1),
        ("AGENT_TOOL_TOP_K", 10),
        ("AGENT_TOOL_RESULT_MAX_CHARS", 200),
        ("AGENT_TOOL_RESULT_MAX_CHARS", 8000),
        ("AGENT_MAX_ARGUMENT_CHARS", 20),
        ("AGENT_MAX_ARGUMENT_CHARS", 500),
        ("AGENT_STEP_MAX_TOKENS", 100),
        ("AGENT_STEP_MAX_TOKENS", 4000),
    ],
)
def test_agent_settings_accept_boundary_values(field: str, value: Any) -> None:
    assert getattr(Settings(_env_file=None, **{field: value}), field) == value


# --- tool registry ----------------------------------------------------------


def test_tool_schemas_are_the_fixed_allow_list() -> None:
    registry, _ = _registry()
    schemas = registry.schemas()
    names = [schema["function"]["name"] for schema in schemas]
    assert tuple(names) == TOOL_NAMES
    assert set(names) == {
        "search_corpus",
        "get_chunk",
        "get_hierarchy_path",
        "get_rates",
        "get_nom_requirements",
        "get_national_notes",
    }
    for schema in schemas:
        params = schema["function"]["parameters"]
        assert params["properties"]["why"]["enum"] == list(WHY_CODES)
        assert "why" in params["required"]


def test_unknown_tool_is_rejected_and_never_dispatched() -> None:
    registry, _ = _registry()
    outcome = registry.execute("drop_table", {"why": "search", "query": "x"})
    assert outcome.status == "error"
    assert outcome.error_type == "UnknownTool"
    assert outcome.results == 0
    assert outcome.evidence == []


def test_unknown_tool_name_is_slugified_for_the_trace_stage() -> None:
    registry, _ = _registry()
    outcome = registry.execute("bad tool/../name", {})
    assert outcome.name.replace("_", "").isalnum()
    assert len(outcome.name) <= 40


def test_unknown_why_code_is_rejected_and_the_handler_is_not_called() -> None:
    reader = _Reader({"chunk_node_04021001": _row("chunk_node_04021001", code="04021001")})
    registry, _ = _registry(reader=reader)
    outcome = registry.execute(
        "get_rates", {"code": "04021001", "why": "because_i_want_to"}
    )
    assert outcome.status == "error"
    assert outcome.error_type == "ValidationError"
    assert reader.calls == []
    assert outcome.why == "invalid"


def test_extra_arguments_are_rejected() -> None:
    registry, _ = _registry()
    outcome = registry.execute(
        "get_rates", {"code": "04021001", "why": "lookup_rates", "sql": "drop"}
    )
    assert outcome.status == "error"
    assert outcome.error_type == "ValidationError"


def test_oversized_string_argument_is_rejected_before_the_tool_runs() -> None:
    retrieval = _Retrieval()
    registry, _ = _registry(retrieval=retrieval, AGENT_MAX_ARGUMENT_CHARS=20)
    outcome = registry.execute("search_corpus", {"why": "search", "query": "x" * 21})
    assert outcome.status == "error"
    assert outcome.error_type == "ValueError"
    assert retrieval.calls == []


def test_bad_code_format_is_rejected() -> None:
    registry, _ = _registry()
    outcome = registry.execute(
        "get_rates", {"why": "lookup_rates", "code": "04'; DROP TABLE chunks;--"}
    )
    assert outcome.status == "error"


def test_tool_failure_is_an_error_outcome_not_an_exception() -> None:
    registry, _ = _registry(retrieval=_Retrieval(raises=True))
    outcome = registry.execute("search_corpus", {"why": "search", "query": "leche"})
    assert outcome.status == "error"
    assert outcome.error_type == "RuntimeError"
    assert outcome.evidence == []


def test_tool_result_text_is_capped_per_evidence_item() -> None:
    long_text = "x" * 500
    reader = _Reader(
        {
            "chunk_x": {
                "chunk_id": "chunk_x",
                "document_id": "doc_x",
                "text": long_text,
                "token_count": 10,
                "metadata": {"kind": "uploaded_doc"},
            }
        }
    )
    registry, _ = _registry(reader=reader, AGENT_TOOL_RESULT_MAX_CHARS=200)
    outcome = registry.execute("get_chunk", {"why": "lookup_chunk", "chunk_id": "chunk_x"})
    assert outcome.status == "ok"
    assert len(outcome.evidence) == 1
    assert len(outcome.evidence[0].text) == 200


def test_get_rates_reads_metadata_and_returns_unscored_evidence() -> None:
    meta = {
        "kind": "tariff_node",
        "level": "fraccion8",
        "code": "04021001",
        "formatted_code": "0402.10.01",
        "description": "Leche en polvo o en pastillas.",
        "igi_text": "45",
        "igi_kind": "ad_valorem",
        "igi_value": 45.0,
        "ige_text": "Ex.",
        "ige_kind": "exento",
        "ige_value": 0.0,
        "unit_name": "Kg",
        "rate_effective_from": "2022-12-12",
        "rate_effective_to": None,
        "validity_basis": "legal",
    }
    reader = _Reader({"chunk_node_04021001": _row("chunk_node_04021001", **meta)})
    registry, _ = _registry(reader=reader)
    outcome = registry.execute("get_rates", {"why": "lookup_rates", "code": "0402.10.01"})
    assert outcome.status == "ok"
    assert outcome.results == 1
    assert "IGI: 45 (ad_valorem)" in outcome.message
    assert "IGE: Ex. (exento)" in outcome.message
    assert "Unidad: Kg" in outcome.message
    chunk = outcome.evidence[0]
    assert chunk.chunk_id == "chunk_node_04021001"
    assert chunk.vector_score is None and chunk.rerank_score is None and chunk.score == 0.0


def test_get_rates_missing_code_returns_zero_results() -> None:
    registry, _ = _registry()
    outcome = registry.execute("get_rates", {"why": "lookup_rates", "code": "04021001"})
    assert outcome.status == "ok"
    assert outcome.results == 0
    assert outcome.evidence == []


def test_get_hierarchy_path_lists_the_ancestors() -> None:
    meta = {
        "kind": "tariff_node",
        "level": "fraccion8",
        "code": "04021001",
        "description": "Leche en polvo o en pastillas.",
        "parent_path": [
            {"level": "hs2", "code": "04", "description": "Leche y productos lácteos."},
            {"level": "hs4", "code": "0402", "description": "Leche y nata."},
        ],
    }
    reader = _Reader({"chunk_node_04021001": _row("chunk_node_04021001", **meta)})
    registry, _ = _registry(reader=reader)
    outcome = registry.execute(
        "get_hierarchy_path", {"why": "lookup_path", "code": "04021001"}
    )
    assert outcome.status == "ok"
    assert "hs2: 04" in outcome.message
    assert "fraccion8: 04021001" in outcome.message


def test_nom_and_notes_tools_delegate_with_top_k() -> None:
    reader = _Reader()
    reader.noms = [_row("chunk_nom_1", kind="nom_requirement", code="04021001")]
    reader.notes = [_row("chunk_note_04_1", kind="national_note", chapter="04")]
    registry, settings = _registry(reader=reader, AGENT_TOOL_TOP_K=3)
    nom = registry.execute("get_nom_requirements", {"why": "lookup_nom", "code": "04021001"})
    note = registry.execute(
        "get_national_notes", {"why": "lookup_notes", "chapter": "4"}
    )
    assert nom.status == "ok" and nom.results == 1
    assert note.status == "ok" and note.results == 1
    assert note.message.startswith("1 nota(s) nacionales para el capítulo 04")
    assert settings.AGENT_TOOL_TOP_K == 3


def test_search_corpus_returns_unscored_tool_evidence() -> None:
    scored = ScoredChunk(
        chunk_id="chunk_1",
        document_id="doc_1",
        text="Fracción 0402.10.01",
        metadata={"kind": "tariff_node", "code": "04021001"},
        score=0.91,
        vector_score=0.95,
        rerank_score=0.9,
    )
    retrieval = _Retrieval([scored])
    registry, _ = _registry(retrieval=retrieval)
    outcome = registry.execute("search_corpus", {"why": "search", "query": "leche en polvo"})
    assert outcome.status == "ok"
    assert outcome.results == 1
    assert retrieval.calls[0]["top_k"] == 8
    chunk = outcome.evidence[0]
    assert chunk.vector_score is None and chunk.rerank_score is None and chunk.score == 0.0


def test_argument_hash_is_stable_and_never_carries_the_text() -> None:
    registry, _ = _registry()
    args = {"why": "search", "query": "leche en polvo descremada"}
    first = registry.execute("search_corpus", args)
    second = registry.execute("search_corpus", args)
    assert first.arg_hash == second.arg_hash
    assert len(first.arg_hash) == 64
    assert "leche" not in first.arg_hash
    assert first.args == 2
