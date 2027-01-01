"""Aggregate metrics computed from trace events, request log and the usage ledger.

Pure ``compute_metrics`` for unit tests plus ``collect_metrics`` reading
``trace_events`` and ``request_log`` with SQLAlchemy; missing tables return
zeros, never an error (spec 022). No Prometheus.
"""

from __future__ import annotations

import json
from typing import Any

import structlog

__all__ = ["collect_metrics", "compute_metrics"]


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8", "ignore")
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _avg(values: list[float]) -> float:
    return round(sum(values) / len(values), 4) if values else 0.0


def compute_metrics(
    trace_events: list[dict[str, Any]],
    request_log: list[dict[str, Any]],
    usage_totals: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Aggregate status counts and per-stage metrics from rows and ledger totals."""
    status_counts: dict[str, int] = {}
    for row in request_log or []:
        status = str(row.get("status") or "unknown")
        status_counts[status] = status_counts.get(status, 0) + 1
    requests = sum(status_counts.values())
    abstained = status_counts.get("abstained", 0) + status_counts.get("no_evidence", 0)

    scope_gate_refusals = 0
    scope_gate_degraded = 0
    candidate_values: list[float] = []
    coverage_values: list[float] = []
    latencies: dict[str, list[float]] = {}
    cache_hits = 0
    cache_misses = 0

    for row in trace_events or []:
        stage = str(row.get("stage") or "")
        data = _as_dict(row.get("data"))
        if stage == "scope_gate":
            if data.get("decision") == "out_of_scope":
                scope_gate_refusals += 1
            if data.get("via") == "degraded":
                scope_gate_degraded += 1
        elif stage == "retrieve":
            candidates = data.get("candidates")
            if isinstance(candidates, (int, float)) and not isinstance(candidates, bool):
                candidate_values.append(float(candidates))
        elif stage == "guard":
            coverage = data.get("coverage")
            if isinstance(coverage, (int, float)) and not isinstance(coverage, bool):
                coverage_values.append(float(coverage))
        elif stage == "cache":
            if data.get("hit") is True:
                cache_hits += 1
            else:
                cache_misses += 1
        latency = data.get("latency_ms")
        if isinstance(latency, (int, float)) and not isinstance(latency, bool) and stage:
            latencies.setdefault(stage, []).append(float(latency))

    return {
        "requests": requests,
        "status_counts": status_counts,
        "abstention_rate": round(abstained / requests, 4) if requests else 0.0,
        "scope_gate_refusals": scope_gate_refusals,
        "scope_gate_degraded": scope_gate_degraded,
        "retrieval_candidate_avg": _avg(candidate_values),
        "citation_coverage_avg": _avg(coverage_values),
        "stage_latency_ms": {stage: _avg(values) for stage, values in latencies.items()},
        "cache_hits": cache_hits,
        "cache_misses": cache_misses,
        "usage": dict(usage_totals or {}),
    }


def _zero_metrics(usage_totals: dict[str, Any] | None = None) -> dict[str, Any]:
    return compute_metrics([], [], usage_totals or {})


def collect_metrics(engine: Any, usage_totals: dict[str, Any] | None = None) -> dict[str, Any]:
    """Read ``trace_events`` and ``request_log`` and compute the metrics dict.

    Tolerant of a missing table or a broken database: returns zero-filled metrics
    with a ``metrics_unavailable`` warning instead of raising.
    """
    from sqlalchemy import text

    try:
        with engine.connect() as connection:
            trace_rows = connection.execute(
                text("SELECT stage, data FROM trace_events")
            ).mappings().all()
            log_rows = connection.execute(
                text("SELECT status FROM request_log")
            ).mappings().all()
    except Exception as exc:  # noqa: BLE001 - metrics must never break the endpoint
        structlog.get_logger().warning("metrics_unavailable", error_type=type(exc).__name__)
        return _zero_metrics(usage_totals)
    events = [
        {"stage": str(row["stage"]), "data": _as_dict(row["data"])} for row in trace_rows
    ]
    requests = [{"status": str(row["status"])} for row in log_rows]
    return compute_metrics(events, requests, usage_totals or {})
