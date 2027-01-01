"""HTTP middleware: one agent trace log file per classification call.

Every ``POST /v1/classify`` and ``POST /v1/conversations/{id}/messages`` call
finishes with one ``<level>-<timestamp>.txt`` report under the trace log
directory (see ``customs_rag.observability.agent_trace``). The routers mark the
successful outcome on ``request.state.agent_trace``; the error handlers mark
refusals on ``request.state.agent_outcome``; an unhandled exception is
finalized as ``internal_error`` before it is re-raised. Finalizing a trace
never changes the response and never raises.
"""

from __future__ import annotations

from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from customs_rag.observability.agent_trace import finish_call

CLASSIFY_PATH = "/v1/classify"
MESSAGES_PREFIX = "/v1/conversations/"
MESSAGES_SUFFIX = "/messages"


def is_classification_call(request: Request) -> bool:
    """True for the POST routes that run the classification pipeline."""
    if request.method != "POST":
        return False
    path = request.url.path
    if path == CLASSIFY_PATH:
        return True
    return path.startswith(MESSAGES_PREFIX) and path.endswith(MESSAGES_SUFFIX)


def _default_outcome(status_code: int) -> str:
    if status_code >= 500:
        return "internal_error"
    if status_code >= 400:
        return "client_error"
    return "completed"


def mark_classification(request: Request, answer: Any) -> None:
    """Record the outcome and the result summary of a completed classification call."""
    confidence = getattr(answer, "confidence", None)
    result = getattr(answer, "result", None)
    generation = getattr(answer, "generation", None)
    trace = getattr(answer, "trace", None)
    details: dict[str, Any] = {
        "status": answer.status,
        "result_code": (
            getattr(result, "formatted_code", None) or getattr(result, "code", None)
            if result is not None
            else None
        ),
        "confidence": confidence.score if confidence is not None else None,
        "band": confidence.band if confidence is not None else None,
        "candidates": len(answer.candidates),
        "citations": len(answer.citations),
        "model": generation.model if generation is not None else None,
        "latency_ms": trace.latency_ms if trace is not None else None,
    }
    query = getattr(answer, "query", None)
    if query is not None:
        details["user_query"] = getattr(query, "text", None)
        details["search_query"] = getattr(query, "reformulated", None)
        details["query_variants"] = len(getattr(query, "variants", None) or [])
    issues: list[str] = []
    if answer.status == "abstained" and confidence is not None:
        issues.append(
            f"confidence {confidence.score:.2f} is below the threshold "
            f"{confidence.threshold:.2f}"
        )
    for missing in answer.missing_evidence:
        detail = getattr(missing, "detail", None)
        if detail:
            issues.append(str(detail))
    request.state.agent_trace = {"outcome": answer.status, "details": details, "issues": issues}


def mark_error(request: Request, code: str) -> None:
    """Record the error code of a refused or failed classification call."""
    try:
        request.state.agent_outcome = code
    except Exception:  # noqa: BLE001 - marking is best effort
        return


def _resolve_sink(request: Request) -> Any:
    from customs_rag.shared.dependencies import get_trace_sink

    provider = request.app.dependency_overrides.get(get_trace_sink, get_trace_sink)
    try:
        return provider()
    except Exception:  # noqa: BLE001 - tracing must never break a request
        return None


class AgentTraceMiddleware(BaseHTTPMiddleware):
    """Write the per-call agent trace log after the response is produced."""

    async def dispatch(self, request: Request, call_next):
        if not is_classification_call(request):
            return await call_next(request)
        request_id = getattr(request.state, "request_id", "")
        trace_id = getattr(request.state, "trace_id", "")
        route = f"{request.method} {request.url.path}"
        try:
            response = await call_next(request)
        except Exception:
            self._finish(
                request,
                request_id=request_id,
                trace_id=trace_id,
                route=route,
                status_code=500,
                outcome="internal_error",
                details=None,
                issues=["unhandled exception"],
            )
            raise
        marked = getattr(request.state, "agent_trace", None) or {}
        outcome = marked.get("outcome") or getattr(
            request.state, "agent_outcome", None
        ) or _default_outcome(response.status_code)
        self._finish(
            request,
            request_id=request_id,
            trace_id=trace_id,
            route=route,
            status_code=response.status_code,
            outcome=str(outcome),
            details=marked.get("details"),
            issues=marked.get("issues"),
        )
        return response

    def _finish(
        self,
        request: Request,
        *,
        request_id: str,
        trace_id: str,
        route: str,
        status_code: int,
        outcome: str,
        details: dict[str, Any] | None,
        issues: list[str] | None,
    ) -> None:
        sink = _resolve_sink(request)
        if sink is None:
            return
        finish_call(
            sink,
            request_id=request_id,
            trace_id=trace_id,
            route=route,
            status_code=status_code,
            outcome=outcome,
            details=details,
            issues=issues,
        )
