"""Agent trace log files: one timestamped report per classification call.

``AgentTraceSink`` is a ``TraceSink`` adapter that buffers the stage events of
one call (``scope_gate``, ``reformulate``, ``retrieve``, ``rerank``, ``generate``,
``guard``) and, when the call finishes, writes one plain-text report named
``<level>-<timestamp>.txt`` under ``evals/logs_agent_trace/`` (configurable with
``AGENT_TRACE_LOG_DIR``). The report follows the sectioned layout of
``evals/example_run_completition.txt``: a ``SESSION`` header, an ``AUDIT
TRAIL`` with one timestamped line per system call, a ``RESULT`` block and an
``ISSUES`` block for refusals, abstentions and failures.

Log levels in the file name: ``info`` for an answered call, ``warning`` for an
abstention (``abstained`` / ``no_evidence``) or a refusal (422), ``error`` for a
failed dependency or an unhandled error (5xx).

The report never carries the query text: stage events only hold counts, hashes,
latencies, ids and decisions (the never-logged list, ``rules/security.md``).
Writing a trace file must never break a request: every error is logged and
swallowed.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog

from customs_rag.classification.ports import TraceSink
from customs_rag.shared.product import PRODUCT_DISPLAY_NAME

__all__ = [
    "AgentTraceSink",
    "finish_call",
    "level_for_outcome",
    "render_trace",
]

_BANNER = "=" * 78
_RULE = "-" * 78
_MAX_VALUE_CHARS = 64
_MAX_LINE_CHARS = 240
_MAX_NAME_ATTEMPTS = 1000

_WHY_LABELS = {
    "search": "locate candidates",
    "compare_candidates": "compare retrieved candidates",
    "lookup_rates": "look up IGI/IGE rates",
    "lookup_nom": "look up NOM requirements",
    "lookup_notes": "look up national notes",
    "lookup_path": "look up hierarchy path",
    "lookup_chunk": "fetch one chunk",
    "invalid": "invalid arguments",
}

_INPUT_KEYS = ("user_query", "search_query", "query_variants")

_LEVELS_BY_OUTCOME = {
    "answered": "info",
    "abstained": "warning",
    "no_evidence": "warning",
    "query_too_short": "warning",
    "out_of_scope": "warning",
    "validation_error": "warning",
    "llm_unavailable": "error",
    "dependency_unavailable": "error",
    "internal_error": "error",
}


def level_for_outcome(outcome: str, status_code: int) -> str:
    """Log level for the file name: answered is info; refusals/abstentions warning; 5xx error."""
    level = _LEVELS_BY_OUTCOME.get(outcome)
    if level is not None:
        return level
    if status_code >= 500:
        return "error"
    if status_code >= 400:
        return "warning"
    return "info"


@dataclass
class _StageEvent:
    """One recorded system call (stage event) with its wall-clock timestamp."""

    at: datetime
    stage: str
    data: dict[str, Any]


@dataclass
class _CallState:
    """The in-flight events of one ``trace_id`` until the call finishes."""

    request_id: str
    started_at: datetime
    events: list[_StageEvent] = field(default_factory=list)


def _value_text(value: Any) -> str:
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, float):
        text = f"{value:.4f}".rstrip("0").rstrip(".")
    elif value is None:
        text = "-"
    elif isinstance(value, (dict, list, tuple)):
        text = json.dumps(value, ensure_ascii=False, default=str)
    else:
        text = str(value)
    if len(text) > _MAX_VALUE_CHARS:
        return text[: _MAX_VALUE_CHARS - 1] + "…"
    return text


def _clock_text(moment: datetime) -> str:
    utc = moment.astimezone(UTC)
    return f"{utc.strftime('%H:%M:%S')}.{utc.microsecond // 1000:03d}"


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds")


def render_trace(
    *,
    request_id: str,
    trace_id: str,
    route: str,
    status_code: int,
    outcome: str,
    level: str,
    started_at: datetime,
    finished_at: datetime,
    events: list[_StageEvent],
    details: dict[str, Any] | None = None,
    issues: list[str] | None = None,
) -> str:
    """Render one agent trace report as plain text (the ``example_run_completition`` layout)."""
    duration_ms = max(0.0, (finished_at - started_at).total_seconds() * 1000.0)
    lines = [
        _BANNER,
        f"{PRODUCT_DISPLAY_NAME} — AGENT TRACE",
        _BANNER,
        "",
        "SESSION",
        _RULE,
        f"  started_at  : {_iso(started_at)}",
        f"  finished_at : {_iso(finished_at)}",
        f"  duration_ms : {duration_ms:.1f}",
        f"  route       : {route}",
        f"  request_id  : {request_id}",
        f"  trace_id    : {trace_id}",
        f"  level       : {level}",
        f"  outcome     : {outcome} (HTTP {status_code})",
    ]
    result_details = dict(details or {})
    input_lines: list[str] = []
    for key in _INPUT_KEYS:
        value = result_details.pop(key, None)
        if value is not None and value != "":
            text = str(value).replace("\r", " ").replace("\n", " ")
            input_lines.append(f"  {key:<13} : {text}")
    if input_lines:
        lines += ["", "INPUT", _RULE, *input_lines]
    lines += ["", "AUDIT TRAIL (system calls)", _RULE]
    if events:
        for event in events:
            fields = " ".join(
                f"{key}={_value_text(value)}" for key, value in event.data.items()
            )
            line = f"  [  ok  ] {_clock_text(event.at)}  {event.stage:<13} {fields}"
            lines.append(line.rstrip()[:_MAX_LINE_CHARS])
    else:
        lines.append("  (no stage calls recorded)")
    lines.append("")
    tool_events = [event for event in events if event.stage.startswith("tool:")]
    if tool_events:
        lines += ["TOOLS (agent calls)", _RULE]
        for index, event in enumerate(tool_events, start=1):
            name = event.stage.split(":", 1)[1]
            why = str(event.data.get("why") or "-")
            phrase = _WHY_LABELS.get(why, "invalid arguments")
            line = (
                f"  {index}. {name:<20} why={why} ({phrase}) "
                f"results={event.data.get('results', '-')} "
                f"status={event.data.get('status', '-')} "
                f"latency_ms={event.data.get('latency_ms', '-')}"
            )
            lines.append(line[:_MAX_LINE_CHARS])
        lines.append("")
    agent_event = next((event for event in events if event.stage == "agent"), None)
    if result_details:
        lines += ["RESULT", _RULE]
        result_items = result_details
        if agent_event is not None:
            if result_items.get("agent_tools") is None:
                result_items["agent_tools"] = agent_event.data.get("tool_calls")
            if result_items.get("agent_stop") is None:
                result_items["agent_stop"] = agent_event.data.get("stop_reason")
        for key, value in result_items.items():
            if value is None:
                continue
            lines.append(f"  {key:<11} : {_value_text(value)}"[:_MAX_LINE_CHARS])
        lines.append("")
    issue_lines = [str(issue) for issue in (issues or [])]
    if agent_event is not None:
        stop_reason = agent_event.data.get("stop_reason")
        if stop_reason and stop_reason != "completed":
            limit = agent_event.data.get("limit")
            detail = f"{stop_reason} ({limit})" if limit is not None else str(stop_reason)
            issue_lines.append(
                f"agent stopped: {detail} \u2014 fell back to deterministic pipeline"
            )
    if status_code >= 400 and not issue_lines:
        issue_lines = [f"{outcome} (HTTP {status_code})"]
    if issue_lines:
        lines += ["ISSUES", _RULE]
        # Issues are diagnostic text for the operator: print them in full (no
        # value/line cap), so an abstention reason is never cut mid-word.
        lines += [f"  - {issue}" for issue in issue_lines]
        lines.append("")
    return "\n".join(lines) + "\n"


class AgentTraceSink:
    """Trace sink that writes one ``<level>-<timestamp>.txt`` report per call.

    ``record`` buffers the stage events per ``trace_id`` (and forwards them to an
    optional downstream sink such as ``PostgresTraceSink``). ``finish`` pops the
    buffer and writes the report; the file name starts with the log level
    derived from the call outcome and carries the UTC timestamp of the finish.
    """

    def __init__(
        self,
        directory: Path | str,
        *,
        downstream: TraceSink | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.directory = Path(directory)
        self.downstream = downstream
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.Lock()
        self._calls: dict[str, _CallState] = {}

    # --- TraceSink port ----------------------------------------------------
    def record(self, trace_id: str, request_id: str, stage: str, data: dict[str, Any]) -> None:
        now = self._clock()
        if self.downstream is not None:
            try:
                self.downstream.record(trace_id, request_id, stage, data)
            except Exception as exc:  # noqa: BLE001 - tracing must never break a request
                structlog.get_logger().warning(
                    "trace_sink_downstream_failed", error=type(exc).__name__
                )
        with self._lock:
            state = self._calls.get(trace_id)
            if state is None:
                state = _CallState(request_id=request_id, started_at=now)
                self._calls[trace_id] = state
            state.events.append(_StageEvent(at=now, stage=stage, data=dict(data)))

    # --- finalize one call ---------------------------------------------------
    def finish(
        self,
        *,
        request_id: str,
        trace_id: str,
        route: str,
        status_code: int,
        outcome: str,
        details: dict[str, Any] | None = None,
        issues: list[str] | None = None,
    ) -> Path | None:
        """Write the report file for one call; returns the path, or ``None`` on failure."""
        finished_at = self._clock()
        with self._lock:
            state = self._calls.pop(trace_id, None)
        started_at = state.started_at if state is not None else finished_at
        events = list(state.events) if state is not None else []
        level = level_for_outcome(outcome, status_code)
        text = render_trace(
            request_id=request_id,
            trace_id=trace_id,
            route=route,
            status_code=status_code,
            outcome=outcome,
            level=level,
            started_at=started_at,
            finished_at=finished_at,
            events=events,
            details=details,
            issues=issues,
        )
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            return self._write_new_file(level, finished_at, text)
        except OSError as exc:
            structlog.get_logger().warning(
                "agent_trace_write_failed", error=type(exc).__name__
            )
            return None

    def _write_new_file(self, level: str, moment: datetime, text: str) -> Path:
        """Create a new file named ``<level>-<YYYYMMDD>-<HHMMSS>-<mmm>[-n].txt``."""
        utc = moment.astimezone(UTC)
        stamp = utc.strftime("%Y%m%d-%H%M%S")
        base = f"{level}-{stamp}-{utc.microsecond // 1000:03d}"
        for attempt in range(1, _MAX_NAME_ATTEMPTS + 1):
            name = f"{base}.txt" if attempt == 1 else f"{base}-{attempt}.txt"
            path = self.directory / name
            try:
                with path.open("x", encoding="utf-8", newline="\n") as handle:
                    handle.write(text)
                return path
            except FileExistsError:
                continue
        raise OSError("could not allocate a unique agent trace file name")


def finish_call(
    sink: Any,
    *,
    request_id: str,
    trace_id: str,
    route: str,
    status_code: int,
    outcome: str,
    details: dict[str, Any] | None = None,
    issues: list[str] | None = None,
) -> Path | None:
    """Finalize the agent trace log for the call when ``sink`` writes trace files.

    Sinks that only implement ``record`` (``NoopTraceSink``, ``FakeTraceSink``,
    ``PostgresTraceSink``) are left untouched. Never raises: tracing is best effort.
    """
    finish = getattr(sink, "finish", None)
    if finish is None:
        return None
    try:
        return finish(
            request_id=request_id,
            trace_id=trace_id,
            route=route,
            status_code=status_code,
            outcome=outcome,
            details=details,
            issues=issues,
        )
    except Exception as exc:  # noqa: BLE001 - tracing must never break a request
        structlog.get_logger().warning(
            "agent_trace_finish_failed", error=type(exc).__name__
        )
        return None
