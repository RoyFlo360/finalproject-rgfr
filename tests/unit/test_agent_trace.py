"""Agent trace log files (spec 015): one ``<level>-<timestamp>.txt`` report per call.

Covers the sink in ``customs_rag.observability.agent_trace``, the level rules,
the HTTP middleware that finalizes a file for every ``POST /v1/classify`` and
``POST /v1/conversations/{id}/messages`` call (answered, abstained, refused or
failed), the settings wiring, the never-logged rule for logs/traces and the
spec 024 INPUT/TOOLS sections (the local trace file carries the query text).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from customs_rag.classification.fakes import FakeLLMClient
from customs_rag.classification.repository import build_trace_sink
from customs_rag.observability.agent_trace import (
    AgentTraceSink,
    finish_call,
    level_for_outcome,
)
from customs_rag.observability.trace_sink import (
    FakeTraceSink,
    NoopTraceSink,
    PostgresTraceSink,
)
from customs_rag.shared.config import REPO_ROOT, Settings
from tests.conftest import build_settings
from tests.integration.test_classify_api import build_test_app

QUERY = "leche en polvo descremada para importar a México"
OFF_TOPIC = "dame la receta de la tarta de manzana"
FILE_RE = re.compile(r"^(info|warning|error)-\d{8}-\d{6}-\d{3}(?:-\d+)?\.txt$")
CLOCK_RE = re.compile(r"\b\d{2}:\d{2}:\d{2}\.\d{3}\b")
FIXED = datetime(2026, 12, 29, 18, 30, 45, 123000, tzinfo=UTC)


def _clock(*moments: datetime):
    remaining = list(moments)

    def _now() -> datetime:
        return remaining.pop(0) if len(remaining) > 1 else remaining[0]

    return _now


def _files(directory: Path) -> list[Path]:
    return sorted(directory.glob("*.txt"))


# --- file naming and format -------------------------------------------------


def test_level_for_outcome_maps_outcomes_to_file_prefixes() -> None:
    assert level_for_outcome("answered", 200) == "info"
    assert level_for_outcome("abstained", 200) == "warning"
    assert level_for_outcome("no_evidence", 200) == "warning"
    assert level_for_outcome("out_of_scope", 422) == "warning"
    assert level_for_outcome("query_too_short", 422) == "warning"
    assert level_for_outcome("validation_error", 422) == "warning"
    assert level_for_outcome("llm_unavailable", 503) == "error"
    assert level_for_outcome("dependency_unavailable", 503) == "error"
    assert level_for_outcome("internal_error", 500) == "error"
    assert level_for_outcome("something_else", 500) == "error"
    assert level_for_outcome("something_else", 422) == "warning"
    assert level_for_outcome("something_else", 200) == "info"


def test_finish_writes_an_info_file_named_with_timestamp_and_report_sections(
    tmp_path: Path,
) -> None:
    sink = AgentTraceSink(
        tmp_path, clock=_clock(FIXED, FIXED, FIXED + timedelta(milliseconds=42))
    )
    sink.record("tr_1", "req_1", "scope_gate", {"decision": "in_scope", "chars": 48})
    sink.record("tr_1", "req_1", "retrieve", {"candidates": 2})
    path = sink.finish(
        request_id="req_1",
        trace_id="tr_1",
        route="POST /v1/classify",
        status_code=200,
        outcome="answered",
        details={"status": "answered", "result_code": "0402.10.01", "confidence": 0.93},
    )
    assert path is not None and path.name == "info-20261229-183045-165.txt"
    assert FILE_RE.match(path.name)
    text = path.read_text(encoding="utf-8")
    assert "PACA — Product Analysis & Classification Agent — AGENT TRACE" in text
    assert "SESSION" in text and "AUDIT TRAIL (system calls)" in text and "RESULT" in text
    assert "started_at  : 2026-12-29T18:30:45.123+00:00" in text
    assert "finished_at : 2026-12-29T18:30:45.165+00:00" in text
    assert "duration_ms : 42.0" in text
    assert "request_id  : req_1" in text and "trace_id    : tr_1" in text
    assert "level       : info" in text
    assert "outcome     : answered (HTTP 200)" in text
    gate_line = next(line for line in text.splitlines() if "scope_gate" in line)
    retrieve_line = next(line for line in text.splitlines() if "retrieve" in line)
    assert gate_line.lstrip().startswith("[  ok  ] 18:30:45.123")
    assert CLOCK_RE.search(gate_line)
    assert "decision=in_scope chars=48" in gate_line
    assert retrieve_line.index("18:30:45.123") > 0
    assert "result_code : 0402.10.01" in text
    assert "ISSUES" not in text


def test_finish_writes_warning_and_error_prefixes_from_the_outcome(tmp_path: Path) -> None:
    sink = AgentTraceSink(tmp_path, clock=lambda: FIXED)
    refused = sink.finish(
        request_id="req_2",
        trace_id="tr_2",
        route="POST /v1/classify",
        status_code=422,
        outcome="out_of_scope",
    )
    assert refused is not None and refused.name.startswith("warning-")
    text = refused.read_text(encoding="utf-8")
    assert "outcome     : out_of_scope (HTTP 422)" in text
    assert "(no stage calls recorded)" in text
    assert "ISSUES" in text and "out_of_scope" in text

    failed = sink.finish(
        request_id="req_3",
        trace_id="tr_3",
        route="POST /v1/classify",
        status_code=503,
        outcome="llm_unavailable",
        issues=["provider failed"],
    )
    assert failed is not None and failed.name.startswith("error-")
    error_text = failed.read_text(encoding="utf-8")
    assert "ISSUES" in error_text and "- provider failed" in error_text


def test_two_calls_in_the_same_millisecond_get_distinct_files(tmp_path: Path) -> None:
    sink = AgentTraceSink(tmp_path, clock=lambda: FIXED)
    first = sink.finish(
        request_id="req_a", trace_id="tr_a", route="POST /v1/classify",
        status_code=200, outcome="answered",
    )
    second = sink.finish(
        request_id="req_b", trace_id="tr_b", route="POST /v1/classify",
        status_code=200, outcome="answered",
    )
    assert first is not None and second is not None and first != second
    assert first.name == "info-20261229-183045-123.txt"
    assert second.name == "info-20261229-183045-123-2.txt"
    assert "req_a" in first.read_text(encoding="utf-8")
    assert "req_b" in second.read_text(encoding="utf-8")


def test_render_trace_lists_events_in_order_with_values(tmp_path: Path) -> None:
    sink = AgentTraceSink(
        tmp_path, clock=_clock(FIXED, FIXED, FIXED, FIXED + timedelta(milliseconds=5))
    )
    sink.record("tr_r", "req_r", "scope_gate", {"decision": "in_scope"})
    sink.record("tr_r", "req_r", "guard", {"kept": 0, "coverage": 0.0})
    path = sink.finish(
        request_id="req_r",
        trace_id="tr_r",
        route="POST /v1/classify",
        status_code=200,
        outcome="abstained",
        details={"status": "abstained", "confidence": 0.4, "result_code": None},
        issues=["confidence 0.40 is below the threshold 0.70"],
    )
    assert path is not None and path.name.startswith("warning-")
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert lines[0] == "=" * 78
    gate = next(line for line in lines if " scope_gate " in line)
    guard = next(line for line in lines if " guard " in line)
    assert lines.index(gate) < lines.index(guard)
    assert "kept=0 coverage=0" in guard
    assert "confidence  : 0.4" in text and "result_code" not in text
    assert "- confidence 0.40 is below the threshold 0.70" in text


def test_finish_call_ignores_sinks_without_finish_and_never_raises(tmp_path: Path) -> None:
    assert finish_call(NoopTraceSink(), request_id="r", trace_id="t", route="x",
                       status_code=200, outcome="answered") is None
    assert finish_call(FakeTraceSink([]), request_id="r", trace_id="t", route="x",
                       status_code=200, outcome="answered") is None

    class _Boom:
        def finish(self, **kwargs):
            raise RuntimeError("disk on fire")

    assert finish_call(_Boom(), request_id="r", trace_id="t", route="x",
                       status_code=200, outcome="answered") is None


def test_sink_forwards_events_to_a_downstream_sink(tmp_path: Path) -> None:
    downstream = FakeTraceSink([])
    sink = AgentTraceSink(tmp_path, downstream=downstream, clock=lambda: FIXED)
    sink.record("tr_d", "req_d", "scope_gate", {"decision": "in_scope"})
    assert downstream.events == [
        {"trace_id": "tr_d", "request_id": "req_d", "stage": "scope_gate",
         "data": {"decision": "in_scope"}}
    ]


def test_unwritable_directory_is_swallowed(tmp_path: Path) -> None:
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("x", encoding="utf-8")
    sink = AgentTraceSink(blocker, clock=lambda: FIXED)
    sink.record("tr_x", "req_x", "scope_gate", {"decision": "in_scope"})
    assert sink.finish(request_id="req_x", trace_id="tr_x", route="POST /v1/classify",
                       status_code=200, outcome="answered") is None


# --- settings and factory wiring -------------------------------------------


def test_settings_default_to_the_repo_trace_log_directory() -> None:
    settings = Settings(_env_file=None)
    assert settings.AGENT_TRACE_LOG_ENABLED is True
    assert settings.AGENT_TRACE_LOG_DIR == "evals/logs_agent_trace"
    assert settings.agent_trace_log_dir == REPO_ROOT / "evals" / "logs_agent_trace"


def test_absolute_trace_log_directory_is_kept(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, AGENT_TRACE_LOG_DIR=str(tmp_path))
    assert settings.agent_trace_log_dir == tmp_path


def test_build_trace_sink_wraps_with_the_agent_trace_sink_when_enabled(tmp_path: Path) -> None:
    enabled = build_settings(AGENT_TRACE_LOG_ENABLED=True, AGENT_TRACE_LOG_DIR=str(tmp_path))
    sink = build_trace_sink(None, fake=True, settings=enabled)
    assert isinstance(sink, AgentTraceSink)
    assert sink.directory == tmp_path
    assert sink.downstream is None

    disabled = build_settings(AGENT_TRACE_LOG_ENABLED=False)
    assert isinstance(build_trace_sink(None, fake=True, settings=disabled), NoopTraceSink)
    assert isinstance(build_trace_sink(None, fake=True), NoopTraceSink)


def test_build_trace_sink_keeps_postgres_when_logging_is_disabled() -> None:
    held = build_settings(AGENT_TRACE_LOG_ENABLED=False)
    sink = build_trace_sink(object(), fake=False, settings=held)
    assert isinstance(sink, PostgresTraceSink)


# --- through the HTTP API: one file per call --------------------------------


def _app_with_trace(tmp_path: Path, **settings_overrides):
    sink = AgentTraceSink(tmp_path)
    settings = build_settings(ABSTENTION_THRESHOLD=0.05, **settings_overrides)
    app, llm, *_ = build_test_app(settings, trace=sink)
    return TestClient(app), llm


def test_each_classify_call_writes_one_timestamped_trace_file(tmp_path: Path) -> None:
    client, _ = _app_with_trace(tmp_path)
    before = datetime.now(UTC) - timedelta(seconds=1)
    first = client.post("/v1/classify", json={"query": QUERY})
    assert first.status_code == 200
    files = _files(tmp_path)
    assert len(files) == 1
    assert files[0].name.startswith("info-") and FILE_RE.match(files[0].name)
    text = files[0].read_text(encoding="utf-8")
    assert f"request_id  : {first.headers['X-Request-Id']}" in text
    assert f"trace_id    : {first.json()['trace_id']}" in text
    assert "outcome     : answered (HTTP 200)" in text
    assert "route       : POST /v1/classify" in text
    for stage in ("scope_gate", "reformulate", "retrieve", "guard", "generate"):
        assert f" {stage} " in text or f" {stage}\n" in text or f"  {stage}" in text
    assert "result_code : 0402.10.01" in text
    stamp = files[0].name[len("info-"):-len(".txt")]
    created = datetime.strptime(stamp[:15], "%Y%m%d-%H%M%S").replace(tzinfo=UTC)
    assert before <= created <= datetime.now(UTC) + timedelta(seconds=1)
    # Spec 024: the local trace file carries the INPUT section (user query and
    # reformulated query) for operator review; logs/traces still redact it.
    assert "INPUT" in text
    assert "user_query" in text and "leche" in text.lower() and "descremada" in text.lower()
    assert "search_query" in text
    assert "query_hash=" in text

    second = client.post("/v1/classify", json={"query": QUERY})
    assert second.status_code == 200
    assert len(_files(tmp_path)) == 2


def test_abstained_call_writes_a_warning_trace_with_the_threshold_issue(tmp_path: Path) -> None:
    sink = AgentTraceSink(tmp_path)
    settings = build_settings(ABSTENTION_THRESHOLD=0.99)
    app, *_ = build_test_app(settings, trace=sink)
    response = TestClient(app).post("/v1/classify", json={"query": QUERY})
    assert response.status_code == 200 and response.json()["status"] == "abstained"
    files = _files(tmp_path)
    assert len(files) == 1 and files[0].name.startswith("warning-")
    text = files[0].read_text(encoding="utf-8")
    assert "outcome     : abstained (HTTP 200)" in text
    assert "ISSUES" in text and "below the threshold" in text


def test_refused_call_writes_a_warning_trace_without_result_section(tmp_path: Path) -> None:
    client, _ = _app_with_trace(tmp_path)
    response = client.post("/v1/classify", json={"query": OFF_TOPIC})
    assert response.status_code == 422
    files = _files(tmp_path)
    assert len(files) == 1 and files[0].name.startswith("warning-")
    text = files[0].read_text(encoding="utf-8")
    assert "outcome     : out_of_scope (HTTP 422)" in text
    assert "scope_gate" in text and "decision=out_of_scope" in text
    assert "RESULT" not in text
    assert "ISSUES" in text


@pytest.mark.parametrize(("query", "outcome"), [
    ("hola", "validation_error"),
    ("leche pol", "validation_error"),
])
def test_short_query_writes_a_warning_trace(tmp_path: Path, query: str, outcome: str) -> None:
    client, _ = _app_with_trace(tmp_path)
    response = client.post("/v1/classify", json={"query": query})
    assert response.status_code == 422
    files = _files(tmp_path)
    assert len(files) == 1 and files[0].name.startswith("warning-")
    assert f"outcome     : {outcome} (HTTP 422)" in files[0].read_text(encoding="utf-8")


def test_llm_outage_writes_an_error_trace(tmp_path: Path) -> None:
    sink = AgentTraceSink(tmp_path)
    settings = build_settings(ABSTENTION_THRESHOLD=0.05)
    llm = FakeLLMClient(raise_on={"classification"})
    app, *_ = build_test_app(settings, llm=llm, trace=sink)
    response = TestClient(app).post("/v1/classify", json={"query": QUERY})
    assert response.status_code == 503
    files = _files(tmp_path)
    assert len(files) == 1 and files[0].name.startswith("error-")
    text = files[0].read_text(encoding="utf-8")
    assert "outcome     : llm_unavailable (HTTP 503)" in text
    assert "scope_gate" in text and "reformulate" in text


def test_unhandled_error_writes_an_error_trace(tmp_path: Path) -> None:
    sink = AgentTraceSink(tmp_path)
    app, *_ = build_test_app(build_settings(), trace=sink)

    def _explode() -> object:
        raise RuntimeError("boom")

    from customs_rag.shared.dependencies import get_classification_service

    app.dependency_overrides[get_classification_service] = _explode
    client = TestClient(app, raise_server_exceptions=False)
    response = client.post("/v1/classify", json={"query": QUERY})
    assert response.status_code == 500
    files = _files(tmp_path)
    assert len(files) == 1 and files[0].name.startswith("error-")
    text = files[0].read_text(encoding="utf-8")
    assert "outcome     : internal_error (HTTP 500)" in text
    assert "boom" not in text


def test_conversation_message_call_writes_its_own_trace(tmp_path: Path) -> None:
    client, _ = _app_with_trace(tmp_path)
    conversation = client.post("/v1/conversations").json()
    response = client.post(
        f"/v1/conversations/{conversation['id']}/messages", json={"query": QUERY}
    )
    assert response.status_code == 200
    files = _files(tmp_path)
    assert len(files) == 1 and files[0].name.startswith("info-")
    text = files[0].read_text(encoding="utf-8")
    assert f"route       : POST /v1/conversations/{conversation['id']}/messages" in text


def test_non_classification_routes_write_no_trace_file(tmp_path: Path) -> None:
    client, _ = _app_with_trace(tmp_path)
    assert client.get("/v1/health").status_code == 200
    assert client.get("/v1/health/ready").status_code in (200, 503)
    assert client.get("/v1/trace/tr_missing").status_code == 404
    assert client.post("/v1/conversations").status_code == 201
    assert _files(tmp_path) == []


def test_long_issues_are_printed_in_full_without_truncation(tmp_path: Path) -> None:
    sink = AgentTraceSink(tmp_path, clock=lambda: FIXED)
    long_issue = (
        "Los fragmentos disponibles no permiten determinar cuál NICO corresponde "
        "a la mercancía descrita; se requiere confirmar la composición mineralógica."
    )
    path = sink.finish(
        request_id="req_long",
        trace_id="tr_long",
        route="POST /v1/classify",
        status_code=200,
        outcome="abstained",
        issues=["confidence 0.54 is below the threshold 0.70", long_issue],
    )
    assert path is not None
    text = path.read_text(encoding="utf-8")
    assert f"  - {long_issue}" in text
    assert "…" not in text


def test_compose_mounts_the_trace_log_folder_and_env_example_lists_the_settings() -> None:
    import yaml

    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    api = compose["services"]["api"]
    mounts = [str(item) for item in api.get("volumes", [])]
    assert any("./evals/logs_agent_trace:/srv/agent-traces" in mount for mount in mounts), mounts
    assert api["environment"]["AGENT_TRACE_LOG_DIR"] == "/srv/agent-traces"
    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "AGENT_TRACE_LOG_ENABLED=true" in env_example
    assert "AGENT_TRACE_LOG_DIR=evals/logs_agent_trace" in env_example


def test_render_trace_adds_input_and_tools_sections(tmp_path: Path) -> None:
    sink = AgentTraceSink(tmp_path, clock=_clock(FIXED, FIXED))
    sink.record(
        "tr_1",
        "req_1",
        "tool:get_rates",
        {
            "why": "lookup_rates",
            "results": 1,
            "latency_ms": 1.25,
            "status": "ok",
            "args": 2,
            "arg_hash": "a" * 64,
        },
    )
    sink.record(
        "tr_1",
        "req_1",
        "agent",
        {
            "steps": 2,
            "tool_calls": 1,
            "tools": ["get_rates"],
            "stop_reason": "completed",
            "tokens_in": 10,
            "tokens_out": 5,
            "cost_usd": 0.01,
        },
    )
    path = sink.finish(
        request_id="req_1",
        trace_id="tr_1",
        route="POST /v1/classify",
        status_code=200,
        outcome="answered",
        details={
            "status": "answered",
            "confidence": 0.9,
            "user_query": "agua mineral sin gas",
            "search_query": "agua mineral embotellada sin gas",
            "query_variants": 3,
        },
    )
    assert path is not None
    text = path.read_text(encoding="utf-8")
    assert "INPUT" in text
    assert "user_query" in text and "agua mineral sin gas" in text
    assert "search_query" in text and "agua mineral embotellada sin gas" in text
    assert "TOOLS (agent calls)" in text
    assert "1. get_rates" in text
    assert "why=lookup_rates (look up IGI/IGE rates)" in text
    assert "results=1 status=ok" in text
    assert "confidence  : 0.9" in text
    assert "user_query" not in text.split("RESULT", 1)[1]
