"""Guarded Pydantic Logfire export (spec 017).

``configure_logfire(settings, app=None)`` is a no-op unless ``LOGFIRE_ENABLED``
and a non-empty ``LOGFIRE_TOKEN`` are configured: hermetic runs and token-less
deployments never import the SDK or attempt an export. ``LogfireTraceSink``
forwards every stage event to its downstream sink and emits a redacted copy to
Logfire (never-logged keys dropped, values capped at 400 characters).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import structlog

if TYPE_CHECKING:
    from customs_rag.classification.ports import TraceSink

__all__ = [
    "LogfireTraceSink",
    "configure_logfire",
    "logfire_configured",
    "logfire_message",
    "redact_fields",
    "reset_logfire_state",
    "wrap_with_logfire",
]

_STATE = {"configured": False}

NEVER_LOGGED_KEYS: frozenset[str] = frozenset(
    {
        "query",
        "query_text",
        "text",
        "system",
        "user",
        "prompt",
        "payload",
        "response",
        "headers",
        "api_key",
    }
)
_MAX_VALUE_CHARS = 400


def _redact_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value if len(value) <= _MAX_VALUE_CHARS else value[: _MAX_VALUE_CHARS - 1] + "…"
    try:
        rendered = json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        rendered = str(value)
    return rendered if len(rendered) <= _MAX_VALUE_CHARS else rendered[: _MAX_VALUE_CHARS - 1] + "…"


def redact_fields(data: dict[str, Any]) -> dict[str, Any]:
    """Drop never-logged keys and cap every value at 400 characters."""
    return {
        key: _redact_value(value)
        for key, value in (data or {}).items()
        if str(key).lower() not in NEVER_LOGGED_KEYS
    }


def logfire_configured() -> bool:
    """True once ``configure_logfire`` succeeded in this process."""
    return bool(_STATE["configured"])


def reset_logfire_state() -> None:
    """Forget the configured flag (tests only)."""
    _STATE["configured"] = False


def configure_logfire(settings: Any, app: Any = None) -> bool:
    """Configure Logfire once; returns False without a token, an import or an error.

    Any failure is logged as ``logfire_configure_failed`` and swallowed: observability
    must never break startup.
    """
    if not settings.LOGFIRE_ENABLED or not (settings.LOGFIRE_TOKEN or "").strip():
        return False
    if _STATE["configured"]:
        return True
    try:
        import logfire  # lazy: never imported unless a token is configured

        logfire.configure(
            service_name=settings.LOGFIRE_SERVICE_NAME,
            token=settings.LOGFIRE_TOKEN,
            send_to_logfire="if-token-present",
            console=False,
        )
        if app is not None:
            logfire.instrument_fastapi(app)
        logfire.instrument_httpx()
        _STATE["configured"] = True
        structlog.get_logger().info(
            "logfire_configured", service_name=settings.LOGFIRE_SERVICE_NAME
        )
        return True
    except Exception as exc:  # noqa: BLE001 - observability must never break startup
        structlog.get_logger().warning(
            "logfire_configure_failed", error_type=type(exc).__name__
        )
        return False


def logfire_message(stage: str, data: dict[str, Any]) -> None:
    """Emit one redacted trace event to Logfire when configured; otherwise a no-op."""
    if not _STATE["configured"]:
        return
    try:
        import logfire  # lazy

        logfire.info(f"trace_{stage}", **redact_fields(data))
    except Exception as exc:  # noqa: BLE001 - export must never break a request
        structlog.get_logger().warning(
            "logfire_emit_failed", stage=stage, error_type=type(exc).__name__
        )


class LogfireTraceSink:
    """Trace sink that forwards to a downstream sink and to Logfire (redacted)."""

    def __init__(
        self,
        downstream: TraceSink | None = None,
        *,
        emit: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> None:
        self.downstream = downstream
        self._emit = emit or logfire_message

    def record(self, trace_id: str, request_id: str, stage: str, data: dict[str, Any]) -> None:
        if self.downstream is not None:
            try:
                self.downstream.record(trace_id, request_id, stage, data)
            except Exception as exc:  # noqa: BLE001 - tracing must never break a request
                structlog.get_logger().warning(
                    "trace_sink_downstream_failed", error_type=type(exc).__name__
                )
        try:
            self._emit(stage, data)
        except Exception as exc:  # noqa: BLE001 - export must never break a request
            structlog.get_logger().warning(
                "logfire_emit_failed", stage=stage, error_type=type(exc).__name__
            )


def wrap_with_logfire(sink: TraceSink, settings: Any) -> TraceSink:
    """Wrap ``sink`` with Logfire export only when enabled with a token."""
    if settings is None:
        return sink
    if settings.LOGFIRE_ENABLED and (settings.LOGFIRE_TOKEN or "").strip():
        return LogfireTraceSink(sink)
    return sink
