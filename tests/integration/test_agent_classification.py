"""Integration tests: agent path wiring in ClassificationService (spec 023)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from customs_rag.api.main import create_app
from customs_rag.classification.agent import ClassificationAgent
from customs_rag.classification.cache import FakeResponseCache
from customs_rag.classification.fakes import FakeClassificationRepository, FakeLLMClient
from customs_rag.classification.schemas import (
    ClassificationRequest,
    ClassificationResponse,
)
from customs_rag.classification.service import ClassificationService
from customs_rag.classification.tools import ToolRegistry
from customs_rag.corpus.fakes import FakeEmbedder
from customs_rag.observability.agent_trace import AgentTraceSink
from customs_rag.observability.trace_sink import FakeTraceSink
from customs_rag.retrieval.fakes import FakeSearcher
from customs_rag.retrieval.ports import ScoredChunk
from customs_rag.retrieval.rerank import NoopReranker
from customs_rag.retrieval.service import RetrievalService
from customs_rag.shared.config import get_settings
from customs_rag.shared.dependencies import (
    get_classification_repository,
    get_classification_service,
    get_lexicon_provider,
    get_trace_sink,
)
from tests.conftest import build_settings

QUERY = "camisetas de algodón para caballero"
LEXICON = frozenset({"camisetas", "algodón", "caballero"})
CODES = ("04021001", "04021099", "61091003")


def _chunk(code: str, score: float, description: str) -> ScoredChunk:
    formatted = f"{code[:4]}.{code[4:6]}.{code[6:]}"
    meta = {
        "kind": "tariff_node",
        "level": "fraccion8",
        "code": code,
        "formatted_code": formatted,
        "chunk_id": f"chunk_{code}",
        "description": description,
        "igi_kind": "ad_valorem",
        "igi_value": 45.0,
        "ige_kind": "exento",
        "ige_value": 0.0,
        "unit_name": "Kg",
    }
    return ScoredChunk(
        chunk_id=f"chunk_{code}",
        document_id=f"doc_{code}",
        text=f"Fracción {formatted}: {description}",
        metadata=meta,
        score=score,
        vector_score=score,
        rerank_score=score,
    )


def _candidates() -> list[ScoredChunk]:
    return [
        _chunk("04021001", 0.95, "Leche en polvo o en pastillas."),
        _chunk("04021099", 0.83, "Las demás preparaciones lácteas."),
        _chunk("61091003", 0.72, "Camisetas de algodón para caballero."),
    ]


class _Reader:
    def __init__(self, noms: list[dict[str, Any]] | None = None) -> None:
        self.noms = list(noms or [])

    def get_chunk(self, chunk_id: str) -> dict[str, Any] | None:
        return None

    def nom_chunks_for_code(self, code: str, limit: int = 10) -> list[dict[str, Any]]:
        return [row for row in self.noms if row["metadata"].get("code") == code][:limit]

    def national_note_chunks(self, chapter: str, limit: int = 10) -> list[dict[str, Any]]:
        return []


def _nom_row(code: str) -> dict[str, Any]:
    return {
        "chunk_id": "chunk_nom_613",
        "document_id": "doc_nom_613",
        "text": f"Requisito NOM para la fracción {code} — NOM-004-SCFI-2006 (numeral 1).",
        "token_count": 12,
        "metadata": {
            "kind": "nom_requirement",
            "code": code,
            "fraction8": code,
            "nom": "NOM-004-SCFI-2006",
            "numeral": 1,
            "numeral_meaning": "import_noms",
            "scope": "Únicamente: prendas de vestir de algodón.",
            "annex_page": 300,
        },
    }


def _final(chosen: str, cited: list[str]) -> dict[str, Any]:
    return {
        "summary": "Sugerencia basada en la evidencia recuperada.",
        "steps": [
            {
                "step": 1,
                "claim": "La fracción 6109.10.03 corresponde a camisetas de algodón.",
                "evidence_chunk_ids": cited,
                "rule_id": "GIR-1",
            }
        ],
        "chosen_chunk_id": chosen,
        "missing_evidence": [],
    }


def _service(
    settings: Any,
    *,
    llm: FakeLLMClient,
    reader: _Reader | None = None,
    trace: FakeTraceSink | None = None,
    cache: Any = None,
    candidates: list[ScoredChunk] | None = None,
):
    hits = candidates if candidates is not None else _candidates()
    retrieval = RetrievalService(FakeSearcher(hits, hits), FakeEmbedder(), NoopReranker(), settings)
    trace = trace if trace is not None else FakeTraceSink([])
    agent = ClassificationAgent(
        llm,
        ToolRegistry(retrieval, reader or _Reader(), settings),
        settings,
        trace_sink=trace,
    )
    service = ClassificationService(
        retrieval,
        llm,
        settings,
        lexicon_provider=lambda: LEXICON,
        trace_sink=trace,
        cache=cache,
        agent=agent,
    )
    return service, llm, trace


def _app(service: Any, settings: Any, *, repo: Any = None, trace_sink: Any = None):
    app = create_app(settings)
    repo = repo if repo is not None else FakeClassificationRepository()
    overrides = [
        (get_settings, settings),
        (get_classification_service, service),
        (get_classification_repository, repo),
        (get_lexicon_provider, lambda: LEXICON),
    ]
    if trace_sink is not None:
        overrides.append((get_trace_sink, trace_sink))
    for factory, value in overrides:
        app.dependency_overrides[factory] = lambda value=value: value
    return app, repo


def test_agent_disabled_never_invokes_the_agent() -> None:
    llm = FakeLLMClient(tool_script=[{"tool_calls": []}, _final("chunk_61091003", ["chunk_61091003"])])
    settings = build_settings(AGENT_ENABLED=False, ABSTENTION_THRESHOLD=0.05)
    service, _, trace = _service(settings, llm=llm)
    answer = service.classify(
        ClassificationRequest(query=QUERY), request_id="req_a", trace_id="tr_a"
    )
    assert answer.status == "answered"
    assert llm.agent_calls == 0
    assert "agent" not in [event["stage"] for event in trace.events]
    assert "generate" in [event["stage"] for event in trace.events]


def test_agent_picks_candidate_three_with_tool_evidence() -> None:
    reader = _Reader([_nom_row("61091003")])
    script = [
        {
            "tool_calls": [
                {
                    "id": "call_1",
                    "name": "get_nom_requirements",
                    "arguments": {"code": "61091003", "why": "compare_candidates"},
                }
            ]
        },
        _final("chunk_61091003", ["chunk_61091003", "chunk_nom_613"]),
    ]
    llm = FakeLLMClient(tool_script=script)
    settings = build_settings(AGENT_ENABLED=True, ABSTENTION_THRESHOLD=0.05)
    service, _, trace = _service(settings, llm=llm, reader=reader)
    answer = service.classify(
        ClassificationRequest(query=QUERY), request_id="req_a", trace_id="tr_a"
    )
    assert answer.status == "answered"
    assert answer.result is not None
    assert answer.result.code == "61091003"
    assert answer.result.formatted_code == "6109.10.03"
    citation_chunks = [citation.chunk_id for citation in answer.citations]
    assert "chunk_nom_613" in citation_chunks
    assert any(step.evidence_chunk_ids == ["chunk_61091003", "chunk_nom_613"] for step in answer.justification.steps)
    assert answer.related_requirements.noms
    assert answer.related_requirements.noms[0].citation_id is not None
    assert "chunk_nom_613" in answer.trace.retrieved_chunk_ids
    stages = [event["stage"] for event in trace.events]
    assert "tool:get_nom_requirements" in stages
    assert "agent" in stages
    assert "generate" not in stages
    agent_event = next(event for event in trace.events if event["stage"] == "agent")
    assert agent_event["data"]["stop_reason"] == "completed"
    assert agent_event["data"]["tool_calls"] == 1
    assert agent_event["data"]["tools"] == ["get_nom_requirements"]
    tool_event = next(event for event in trace.events if event["stage"] == "tool:get_nom_requirements")
    assert tool_event["data"]["why"] == "compare_candidates"
    assert tool_event["data"]["status"] == "ok"
    assert tool_event["data"]["results"] == 1
    ClassificationResponse.model_validate(answer.model_dump(mode="json"))
    assert llm.agent_calls == 2
    assert llm.classify_calls == 0


def test_agent_failure_falls_back_to_the_deterministic_generation() -> None:
    script = [
        {
            "tool_calls": [
                {
                    "id": "c1",
                    "name": "get_rates",
                    "arguments": {"code": "04021001", "why": "lookup_rates"},
                }
            ]
        }
    ]
    llm = FakeLLMClient(tool_script=script)
    settings = build_settings(
        AGENT_ENABLED=True, AGENT_MAX_STEPS=1, ABSTENTION_THRESHOLD=0.05
    )
    service, _, trace = _service(settings, llm=llm)
    answer = service.classify(
        ClassificationRequest(query=QUERY), request_id="req_a", trace_id="tr_a"
    )
    assert answer.status == "answered"
    assert llm.agent_calls == 1
    assert llm.classify_calls == 1
    stages = [event["stage"] for event in trace.events]
    assert "agent" in stages and "generate" in stages
    agent_event = next(event for event in trace.events if event["stage"] == "agent")
    assert agent_event["data"]["stop_reason"] == "max_steps"


def test_refusal_never_invokes_the_agent() -> None:
    llm = FakeLLMClient(tool_script=[_final("chunk_61091003", ["chunk_61091003"])])
    settings = build_settings(AGENT_ENABLED=True)
    service, _, _ = _service(settings, llm=llm)
    app, _ = _app(service, settings)
    with TestClient(app) as client:
        response = client.post("/v1/classify", json={"query": "dame la receta de la tarta de manzana"})
    assert response.status_code == 422
    assert llm.agent_calls == 0


def test_cache_hit_never_invokes_the_agent() -> None:
    llm = FakeLLMClient(tool_script=[_final("chunk_61091003", ["chunk_61091003"])])
    settings = build_settings(AGENT_ENABLED=True, ABSTENTION_THRESHOLD=0.05)
    cache = FakeResponseCache()
    service, _, _ = _service(settings, llm=llm, cache=cache)
    app, _ = _app(service, settings)
    with TestClient(app) as client:
        first = client.post("/v1/classify", json={"query": QUERY})
        assert first.status_code == 200, first.text
        calls_after_first = llm.agent_calls
        assert calls_after_first == 1
        second = client.post("/v1/classify", json={"query": QUERY})
        assert second.status_code == 200, second.text
    assert llm.agent_calls == calls_after_first
    assert second.json()["generation"]["cache_hit"] == "hit"


def test_trace_log_file_records_tool_lines_and_agent_result_fields(tmp_path: Path) -> None:
    reader = _Reader([_nom_row("61091003")])
    script = [
        {
            "tool_calls": [
                {
                    "id": "call_1",
                    "name": "get_nom_requirements",
                    "arguments": {"code": "61091003", "why": "compare_candidates"},
                }
            ]
        },
        _final("chunk_61091003", ["chunk_61091003", "chunk_nom_613"]),
    ]
    llm = FakeLLMClient(tool_script=script)
    settings = build_settings(AGENT_ENABLED=True, ABSTENTION_THRESHOLD=0.05)
    sink = AgentTraceSink(tmp_path)
    service, _, _ = _service(settings, llm=llm, reader=reader, trace=sink)
    app, _ = _app(service, settings, trace_sink=sink)
    with TestClient(app) as client:
        response = client.post("/v1/classify", json={"query": QUERY})
    assert response.status_code == 200, response.text
    files = list(tmp_path.glob("info-*.txt"))
    assert len(files) == 1
    text = files[0].read_text(encoding="utf-8")
    assert "tool:get_nom_requirements" in text
    assert "why=compare_candidates" in text
    assert "TOOLS (agent calls)" in text
    assert "1. get_nom_requirements" in text
    assert "(compare retrieved candidates)" in text
    assert "agent_tools" in text and "agent_stop" in text
    assert "stop_reason=completed" in text
    assert "args=2 arg_hash=" in text
    assert "INPUT" in text and QUERY in text
    assert "Camisetas de algodón para caballero." not in text
    assert '"code"' not in text
    assert "NOM-004-SCFI-2006" not in text


def test_trace_log_file_adds_agent_stopped_issue_on_fallback(tmp_path: Path) -> None:
    script = [
        {
            "tool_calls": [
                {
                    "id": "c1",
                    "name": "get_rates",
                    "arguments": {"code": "04021001", "why": "lookup_rates"},
                }
            ]
        }
    ]
    llm = FakeLLMClient(tool_script=script)
    settings = build_settings(
        AGENT_ENABLED=True, AGENT_MAX_STEPS=1, ABSTENTION_THRESHOLD=0.05
    )
    sink = AgentTraceSink(tmp_path)
    service, _, _ = _service(settings, llm=llm, trace=sink)
    app, _ = _app(service, settings, trace_sink=sink)
    with TestClient(app) as client:
        response = client.post("/v1/classify", json={"query": QUERY})
    assert response.status_code == 200, response.text
    files = list(tmp_path.glob("*.txt"))
    assert len(files) == 1
    text = files[0].read_text(encoding="utf-8")
    assert "agent stopped: max_steps (1)" in text


def test_get_trace_endpoint_shows_agent_and_tool_rows() -> None:
    reader = _Reader([_nom_row("61091003")])
    script = [
        {
            "tool_calls": [
                {
                    "id": "call_1",
                    "name": "get_nom_requirements",
                    "arguments": {"code": "61091003", "why": "compare_candidates"},
                }
            ]
        },
        _final("chunk_61091003", ["chunk_61091003", "chunk_nom_613"]),
    ]
    llm = FakeLLMClient(tool_script=script)
    settings = build_settings(AGENT_ENABLED=True, ABSTENTION_THRESHOLD=0.05)
    trace = FakeTraceSink([])
    service, _, _ = _service(settings, llm=llm, reader=reader, trace=trace)
    repo = FakeClassificationRepository(trace.events)
    app, _ = _app(service, settings, repo=repo)
    with TestClient(app) as client:
        response = client.post("/v1/classify", json={"query": QUERY})
        assert response.status_code == 200, response.text
        trace_id = response.headers["X-Trace-Id"]
        repo.events = trace.events
        trace_response = client.get(f"/v1/trace/{trace_id}")
    assert trace_response.status_code == 200, trace_response.text
    stages = [event["stage"] for event in trace_response.json()["events"]]
    assert "tool:get_nom_requirements" in stages
    assert "agent" in stages


def test_abstained_agent_answer_exposes_the_chosen_candidate_not_rank_one() -> None:
    reader = _Reader([_nom_row("61091003")])
    script = [
        {
            "tool_calls": [
                {
                    "id": "call_1",
                    "name": "get_nom_requirements",
                    "arguments": {"code": "61091003", "why": "compare_candidates"},
                }
            ]
        },
        _final("chunk_61091003", ["chunk_61091003", "chunk_nom_613"]),
    ]
    llm = FakeLLMClient(tool_script=script)
    settings = build_settings(AGENT_ENABLED=True, ABSTENTION_THRESHOLD=0.99)
    service, _, _ = _service(settings, llm=llm, reader=reader)
    answer = service.classify(
        ClassificationRequest(query=QUERY), request_id="req_a", trace_id="tr_a"
    )
    assert answer.status == "abstained"
    assert answer.result is None
    assert answer.candidates[0].formatted_code == "0402.10.01"
    assert answer.chosen_candidate is not None
    assert answer.chosen_candidate.chunk_id == "chunk_61091003"
    assert answer.chosen_candidate.formatted_code == "6109.10.03"
    assert answer.chosen_candidate.rank == 3
