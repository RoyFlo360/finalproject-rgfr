"""Unit tests: the bounded ClassificationAgent loop (spec 023)."""

from __future__ import annotations

from typing import Any

import pytest

from customs_rag.classification import agent as agent_module
from customs_rag.classification.agent import ClassificationAgent
from customs_rag.classification.fakes import FakeLLMClient
from customs_rag.classification.ports import AgentTurnResult, ToolCallRequest
from customs_rag.classification.tools import ToolRegistry
from customs_rag.observability.trace_sink import FakeTraceSink
from customs_rag.retrieval.ports import RetrievalResult, ScoredChunk
from tests.conftest import build_settings


def _chunk(chunk_id: str, code: str, score: float = 0.9) -> ScoredChunk:
    return ScoredChunk(
        chunk_id=chunk_id,
        document_id=f"doc_{chunk_id}",
        text=f"Fracción {code}: texto de evidencia.",
        metadata={"kind": "tariff_node", "level": "fraccion8", "code": code},
        score=score,
        vector_score=score,
        rerank_score=score,
    )


class _Retrieval:
    def __init__(self, chunks: list[ScoredChunk]) -> None:
        self.chunks = chunks
        self.calls = 0

    def search(self, query: str, *, variants=None, top_k=None, rate_filter=None) -> RetrievalResult:
        self.calls += 1
        return RetrievalResult(candidates=self.chunks[: top_k or len(self.chunks)])


class _Reader:
    def __init__(self, rows: dict[str, dict[str, Any]] | None = None) -> None:
        self.rows = dict(rows or {})

    def get_chunk(self, chunk_id: str) -> dict[str, Any] | None:
        return self.rows.get(chunk_id)

    def nom_chunks_for_code(self, code: str, limit: int = 10) -> list[dict[str, Any]]:
        return []

    def national_note_chunks(self, chapter: str, limit: int = 10) -> list[dict[str, Any]]:
        return []


def _rates_row(code: str) -> dict[str, Any]:
    return {
        "chunk_id": f"chunk_node_{code}",
        "document_id": f"doc_node_{code}",
        "text": f"Fracción {code}: texto de tasas.",
        "token_count": 8,
        "metadata": {
            "kind": "tariff_node",
            "level": "fraccion8",
            "code": code,
            "formatted_code": "0402.10.01",
            "description": "Leche en polvo o en pastillas.",
            "igi_text": "45",
            "igi_kind": "ad_valorem",
            "igi_value": 45.0,
            "ige_kind": "exento",
            "ige_value": 0.0,
            "unit_name": "Kg",
        },
    }


def _build(
    tool_script: list[dict[str, Any]] | None,
    *,
    settings_overrides: dict[str, Any] | None = None,
    llm: Any = None,
    reader: _Reader | None = None,
):
    settings = build_settings(**{"AGENT_ENABLED": True, **(settings_overrides or {})})
    chunks = [_chunk("chunk_04021001", "04021001")]
    llm = llm or FakeLLMClient(tool_script=tool_script)
    trace = FakeTraceSink([])
    registry = ToolRegistry(
        _Retrieval(chunks),
        reader or _Reader({"chunk_node_04021001": _rates_row("04021001")}),
        settings,
    )
    agent = ClassificationAgent(llm, registry, settings, trace_sink=trace)
    return agent, llm, trace, chunks


def _run(agent: ClassificationAgent, chunks: list[ScoredChunk]):
    return agent.run(
        query="leche en polvo descremada para importar",
        search_query="leche en polvo descremada",
        chunks=chunks,
        request_id="req_test",
        trace_id="tr_test",
    )


def _final(chosen: str, cited: list[str]) -> dict[str, Any]:
    return {
        "summary": "Sugerencia basada en la evidencia recuperada.",
        "steps": [
            {
                "step": 1,
                "claim": "Sugerencia basada en la evidencia recuperada.",
                "evidence_chunk_ids": cited,
                "rule_id": None,
            }
        ],
        "chosen_chunk_id": chosen,
        "missing_evidence": [],
    }


def test_agent_completes_after_a_tool_round_trip_and_traces_it() -> None:
    script = [
        {
            "tool_calls": [
                {
                    "id": "call_1",
                    "name": "get_rates",
                    "arguments": {"code": "04021001", "why": "compare_candidates"},
                }
            ]
        },
        _final("chunk_04021001", ["chunk_04021001", "chunk_node_04021001"]),
    ]
    agent, llm, trace, chunks = _build(script)
    outcome = _run(agent, chunks)
    assert outcome.stop_reason == "completed"
    assert outcome.answer is not None
    assert outcome.answer.chosen_chunk_id == "chunk_04021001"
    assert outcome.steps == 2
    assert outcome.tool_calls == 1
    assert outcome.tools == ["get_rates"]
    assert [chunk.chunk_id for chunk in outcome.evidence] == ["chunk_node_04021001"]
    assert llm.agent_calls == 2
    assert llm.last_max_tokens["classification_agent"] == 3000
    stages = [event["stage"] for event in trace.events]
    assert stages == ["tool:get_rates", "agent"]
    tool = trace.events[0]["data"]
    assert tool["why"] == "compare_candidates"
    assert tool["results"] == 1
    assert tool["status"] == "ok"
    assert tool["args"] == 2
    assert len(tool["arg_hash"]) == 64
    summary = trace.events[1]["data"]
    assert summary["steps"] == 2
    assert summary["tool_calls"] == 1
    assert summary["tools"] == ["get_rates"]
    assert summary["stop_reason"] == "completed"
    assert "limit" not in summary


def test_agent_stops_at_max_steps_and_records_the_limit() -> None:
    call = {
        "tool_calls": [
            {"id": "c1", "name": "get_rates", "arguments": {"code": "04021001", "why": "lookup_rates"}}
        ]
    }
    agent, llm, trace, chunks = _build([call, call, call], settings_overrides={"AGENT_MAX_STEPS": 2})
    outcome = _run(agent, chunks)
    assert outcome.stop_reason == "max_steps"
    assert outcome.answer is None
    assert outcome.steps == 2
    assert llm.agent_calls == 2
    assert trace.events[-1]["data"]["stop_reason"] == "max_steps"
    assert trace.events[-1]["data"]["limit"] == 2


def test_agent_stops_at_max_tool_calls() -> None:
    turn = {
        "tool_calls": [
            {"id": "c1", "name": "get_rates", "arguments": {"code": "04021001", "why": "lookup_rates"}},
            {"id": "c2", "name": "get_rates", "arguments": {"code": "04021001", "why": "lookup_rates"}},
        ]
    }
    agent, llm, trace, chunks = _build([turn], settings_overrides={"AGENT_MAX_TOOL_CALLS": 1})
    outcome = _run(agent, chunks)
    assert outcome.stop_reason == "max_tool_calls"
    assert outcome.tool_calls == 1
    assert outcome.answer is None
    assert trace.events[-1]["data"]["limit"] == 1


def test_agent_stops_at_the_cost_cap() -> None:
    class _CostFake:
        def __init__(self) -> None:
            self.calls = 0

        def call_with_tools(self, **kwargs: Any) -> AgentTurnResult:
            self.calls += 1
            return AgentTurnResult(
                content=None,
                tool_calls=[
                    ToolCallRequest(
                        id="c1", name="get_rates", arguments={"code": "04021001", "why": "lookup_rates"}
                    )
                ],
                model="fake",
                tokens_in=10,
                tokens_out=5,
                cost_usd=0.07,
            )

    fake = _CostFake()
    agent, _, trace, chunks = _build([], llm=fake)
    outcome = _run(agent, chunks)
    assert outcome.stop_reason == "cost_cap"
    assert outcome.cost_usd == pytest.approx(0.07)
    assert outcome.tool_calls == 0
    assert trace.events[-1]["data"]["limit"] == 0.06


def test_agent_stops_when_the_wall_clock_exceeds_the_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ticks = iter([0.0, 1000.0, 2000.0, 3000.0])
    monkeypatch.setattr(agent_module, "perf_counter", lambda: next(ticks))
    agent, llm, trace, chunks = _build([])
    outcome = _run(agent, chunks)
    assert outcome.stop_reason == "timeout"
    assert outcome.steps == 0
    assert llm.agent_calls == 0
    assert trace.events[-1]["data"]["stop_reason"] == "timeout"
    assert trace.events[-1]["data"]["limit"] == 60.0


def test_agent_stops_on_llm_unavailable() -> None:
    llm = FakeLLMClient(raise_on={"classification_agent"})
    agent, _, trace, chunks = _build([], llm=llm)
    outcome = _run(agent, chunks)
    assert outcome.stop_reason == "llm_unavailable"
    assert outcome.answer is None
    assert trace.events[-1]["data"]["stop_reason"] == "llm_unavailable"


def test_agent_stops_on_invalid_output() -> None:
    agent, _, trace, chunks = _build([{"summary": "missing chosen chunk"}], settings_overrides={"AGENT_MAX_STEPS": 1})
    outcome = _run(agent, chunks)
    assert outcome.stop_reason == "invalid_output"
    assert outcome.answer is None


def test_agent_counts_and_rejects_an_unknown_tool_without_breaking() -> None:
    script = [
        {
            "tool_calls": [
                {
                    "id": "c1",
                    "name": "run_shell",
                    "arguments": {"why": "search", "command": "rm -rf /"},
                }
            ]
        },
        _final("chunk_04021001", ["chunk_04021001"]),
    ]
    agent, _, trace, chunks = _build(script)
    outcome = _run(agent, chunks)
    assert outcome.stop_reason == "completed"
    assert outcome.tool_calls == 1
    assert outcome.evidence == []
    tool_events = [event for event in trace.events if event["stage"].startswith("tool:")]
    assert len(tool_events) == 1
    assert tool_events[0]["data"]["status"] == "error"
    assert tool_events[0]["data"]["results"] == 0


def test_agent_passes_the_tool_schemas_and_step_cap_to_the_llm() -> None:
    agent, llm, _, chunks = _build([_final("chunk_04021001", ["chunk_04021001"])])
    _run(agent, chunks)
    assert len(llm.last_tools) == 6
    assert {tool["function"]["name"] for tool in llm.last_tools} == {
        "search_corpus",
        "get_chunk",
        "get_hierarchy_path",
        "get_rates",
        "get_nom_requirements",
        "get_national_notes",
    }
    assert llm.last_max_tokens["classification_agent"] == 3000
    assert llm.last_timeouts["classification_agent"] is not None
    assert llm.last_timeouts["classification_agent"] <= 60.0


def test_agent_repairs_an_invalid_final_answer_on_the_next_turn() -> None:
    script = [
        {"summary": "sin elegido"},
        _final("chunk_04021001", ["chunk_04021001"]),
    ]
    agent, llm, _, chunks = _build(script)
    outcome = _run(agent, chunks)
    assert outcome.stop_reason == "completed"
    assert outcome.steps == 2
    assert outcome.answer is not None
    assert outcome.answer.chosen_chunk_id == "chunk_04021001"
    assert llm.agent_calls == 2


def test_coerced_answer_accepts_string_missing_evidence_and_missing_step_numbers() -> None:
    from customs_rag.classification.agent import _coerce_grounded_answer

    content = {
        "summary": "ok",
        "steps": [{"claim": "c", "evidence_chunk_ids": ["chunk_x"]}],
        "chosen_chunk_id": "chunk_x",
        "missing_evidence": ["falta el uso"],
    }
    answer = _coerce_grounded_answer(content)
    assert answer is not None
    assert answer.chosen_chunk_id == "chunk_x"
    assert answer.steps[0].step == 1
    assert answer.missing_evidence[0].detail == "falta el uso"
    assert answer.missing_evidence[0].kind == "missing_evidence"


def test_coerced_answer_rejects_a_payload_without_chosen_chunk() -> None:
    from customs_rag.classification.agent import _coerce_grounded_answer

    assert _coerce_grounded_answer({"summary": "x", "steps": []}) is None
    assert _coerce_grounded_answer("not a dict") is None
