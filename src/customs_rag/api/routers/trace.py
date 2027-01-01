"""GET /v1/trace/{trace_id}: the stage events recorded for one request."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter

from customs_rag.api.deps import resolve
from customs_rag.classification.schemas import TraceResponse
from customs_rag.shared.dependencies import get_classification_repository
from customs_rag.shared.exceptions import NotFoundError

router = APIRouter(prefix="/v1", tags=["trace"])


@router.get(
    "/trace/{trace_id}",
    response_model=TraceResponse,
    responses={404: {"description": "Trace not found"}},
)
async def get_trace(
    trace_id: str,
    repo: Annotated[Any, resolve(get_classification_repository)],
) -> TraceResponse:
    """Return the trace events for ``trace_id``; 404 when unknown."""
    trace = repo.get_trace(trace_id)
    if trace is None:
        raise NotFoundError(f"trace not found: {trace_id}")
    return trace
