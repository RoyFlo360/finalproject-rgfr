"""Unit tests: metrics aggregation (spec 022)."""

from __future__ import annotations

from customs_rag.observability.metrics import compute_metrics


def test_compute_metrics_empty_inputs_are_zero() -> None:
    metrics = compute_metrics([], [], {})
    assert metrics["requests"] == 0 and metrics["status_counts"] == {}
    assert metrics["abstention_rate"] == 0.0
    assert metrics["scope_gate_refusals"] == 0 and metrics["scope_gate_degraded"] == 0
    assert metrics["retrieval_candidate_avg"] == 0.0 and metrics["citation_coverage_avg"] == 0.0
    assert metrics["stage_latency_ms"] == {}
    assert metrics["cache_hits"] == 0 and metrics["cache_misses"] == 0


def test_compute_metrics_aggregates_stages_and_statuses() -> None:
    request_log = [
        {"status": "answered"}, {"status": "answered"}, {"status": "abstained"},
        {"status": "no_evidence"},
    ]
    trace_events = [
        {"stage": "scope_gate", "data": {"decision": "out_of_scope"}},
        {"stage": "scope_gate", "data": {"decision": "in_scope", "via": "degraded"}},
        {"stage": "retrieve", "data": {"candidates": 8, "latency_ms": 10.0}},
        {"stage": "retrieve", "data": {"candidates": 4, "latency_ms": 20.0}},
        {"stage": "guard", "data": {"coverage": 1.0}},
        {"stage": "guard", "data": {"coverage": 0.5}},
        {"stage": "cache", "data": {"hit": True}},
        {"stage": "cache", "data": {"hit": False}},
    ]
    metrics = compute_metrics(trace_events, request_log, {"calls": 2})
    assert metrics["requests"] == 4
    assert metrics["status_counts"] == {"answered": 2, "abstained": 1, "no_evidence": 1}
    assert metrics["abstention_rate"] == 0.5
    assert metrics["scope_gate_refusals"] == 1
    assert metrics["scope_gate_degraded"] == 1
    assert metrics["retrieval_candidate_avg"] == 6.0
    assert metrics["citation_coverage_avg"] == 0.75
    assert metrics["stage_latency_ms"]["retrieve"] == 15.0
    assert metrics["cache_hits"] == 1 and metrics["cache_misses"] == 1
    assert metrics["usage"] == {"calls": 2}


def test_compute_metrics_tolerates_serialized_json_and_missing_keys() -> None:
    metrics = compute_metrics(
        [{"stage": "retrieve", "data": '{"candidates": 6}'},
         {"stage": "unknown", "data": None},
         {"stage": "guard", "data": "not-json"}],
        [{}],
        None,
    )
    assert metrics["retrieval_candidate_avg"] == 6.0
    assert metrics["status_counts"] == {"unknown": 1}
    assert metrics["usage"] == {}


def test_collect_metrics_tolerates_a_missing_table() -> None:
    from sqlalchemy import create_engine

    from customs_rag.observability.metrics import collect_metrics

    engine = create_engine("sqlite://")
    metrics = collect_metrics(engine, {"calls": 0})
    assert metrics["requests"] == 0 and metrics["scope_gate_refusals"] == 0
