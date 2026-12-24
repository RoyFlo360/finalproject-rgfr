"""Trace sinks: persist per-request stage events (in-memory fake, noop, Postgres)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import structlog

from customs_rag.classification.ports import TraceSink

if TYPE_CHECKING:
    from sqlalchemy import Engine

__all__ = ["FakeTraceSink", "NoopTraceSink", "PostgresTraceSink", "TraceSink"]


class NoopTraceSink:
    """Discards every event (databases without a trace table, hermetic runs)."""

    def record(self, trace_id: str, request_id: str, stage: str, data: dict[str, Any]) -> None:
        return None


class FakeTraceSink:
    """In-memory sink appending ``{trace_id, request_id, stage, data}`` dicts."""

    def __init__(self, events: list[dict[str, Any]] | None = None) -> None:
        self.events: list[dict[str, Any]] = events if events is not None else []

    def record(self, trace_id: str, request_id: str, stage: str, data: dict[str, Any]) -> None:
        self.events.append(
            {"trace_id": trace_id, "request_id": request_id, "stage": stage, "data": dict(data)}
        )


class PostgresTraceSink:
    """Inserts rows into ``trace_events``; DB errors are logged and swallowed."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def record(self, trace_id: str, request_id: str, stage: str, data: dict[str, Any]) -> None:
        from sqlalchemy import text

        statement = text(
            "INSERT INTO trace_events (trace_id, request_id, stage, data) "
            "VALUES (:trace_id, :request_id, :stage, CAST(:data AS JSONB))"
        )
        try:
            with self.engine.begin() as connection:
                connection.execute(
                    statement,
                    {
                        "trace_id": trace_id,
                        "request_id": request_id,
                        "stage": stage,
                        "data": _to_json(data),
                    },
                )
        except Exception as exc:  # noqa: BLE001 - tracing must never break a request
            structlog.get_logger().warning(
                "trace_sink_failed", stage=stage, error=type(exc).__name__
            )


def _to_json(data: dict[str, Any]) -> str:
    import json

    return json.dumps(data, ensure_ascii=False, default=str)
