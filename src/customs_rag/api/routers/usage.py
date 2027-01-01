"""GET /v1/usage: running token and cost totals from the in-process ledger (spec 022)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from customs_rag.api.deps import resolve
from customs_rag.shared.dependencies import get_usage_ledger

router = APIRouter(prefix="/v1", tags=["observability"])


class EventTotals(BaseModel):
    calls: int = 0
    cache_hits: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0


class UsageTotalsResponse(BaseModel):
    calls: int = 0
    cache_hits: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    by_event: dict[str, EventTotals] = Field(default_factory=dict)


@router.get("/usage", response_model=UsageTotalsResponse)
async def get_usage(
    ledger: Annotated[Any, resolve(get_usage_ledger)],
) -> UsageTotalsResponse:
    """Return the running usage totals; zeros when no call has been served yet."""
    return UsageTotalsResponse.model_validate(ledger.totals())
