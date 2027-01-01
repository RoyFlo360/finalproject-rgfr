"""POST /v1/classify: the grounded classification suggestion endpoint."""

from __future__ import annotations

from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Request

from customs_rag.api.agent_trace import mark_classification
from customs_rag.api.deps import resolve
from customs_rag.classification.schemas import ClassificationRequest, ClassificationResponse
from customs_rag.shared.dependencies import (
    get_classification_repository,
    get_classification_service,
)

router = APIRouter(prefix="/v1", tags=["classification"])
log = structlog.get_logger()


def _record(
    repo: Any,
    request_id: str,
    trace_id: str,
    status: str,
    *,
    query_text: str | None = None,
    result_code: str | None = None,
) -> None:
    """Write the request_log row; failing to record must never break the response."""
    try:
        repo.record_request(
            request_id, trace_id, status, query_text=query_text, result_code=result_code
        )
    except Exception as exc:  # noqa: BLE001 - logging is best effort
        log.warning("request_log_failed", error_type=type(exc).__name__)


@router.post(
    "/classify",
    response_model=ClassificationResponse,
    responses={
        422: {"description": "Query too short, out of scope or invalid request"},
        503: {"description": "Dependency or LLM unavailable"},
    },
)
async def classify(
    request: Request,
    body: ClassificationRequest,
    service: Annotated[Any, resolve(get_classification_service)],
    repo: Annotated[Any, resolve(get_classification_repository)],
) -> ClassificationResponse:
    """Classify one natural-language product description. Errors propagate as 422/503."""
    state = request.state
    answer: ClassificationResponse = service.classify(
        body, request_id=state.request_id, trace_id=state.trace_id
    )
    mark_classification(request, answer)
    _record(
        repo,
        answer.request_id,
        answer.trace_id,
        answer.status,
        query_text=body.query,
        result_code=answer.result.code if answer.result is not None else None,
    )
    return answer
