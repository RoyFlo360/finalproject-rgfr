"""GET /v1/metrics: aggregate metrics from trace events, request log and ledger (spec 022)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from customs_rag.api.deps import resolve
from customs_rag.shared.dependencies import get_metrics_provider

router = APIRouter(prefix="/v1", tags=["observability"])


class MetricsResponse(BaseModel):
    requests: int = 0
    status_counts: dict[str, int] = Field(default_factory=dict)
    abstention_rate: float = 0.0
    scope_gate_refusals: int = 0
    scope_gate_degraded: int = 0
    retrieval_candidate_avg: float = 0.0
    citation_coverage_avg: float = 0.0
    stage_latency_ms: dict[str, float] = Field(default_factory=dict)
    cache_hits: int = 0
    cache_misses: int = 0
    usage: dict[str, Any] = Field(default_factory=dict)


@router.get("/metrics", response_model=MetricsResponse)
async def get_metrics(
    provider: Annotated[Any, resolve(get_metrics_provider)],
) -> MetricsResponse:
    """Return the aggregate metrics; zero-filled when no rows exist yet."""
    return MetricsResponse.model_validate(provider())
