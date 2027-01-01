"""GET /v1/rerank/status: cross-encoder model load state and download progress (spec 027)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import BaseModel

from customs_rag.api.deps import resolve
from customs_rag.shared.dependencies import get_reranker_status

router = APIRouter(prefix="/v1", tags=["rerank"])


class RerankerStatusResponse(BaseModel):
    enabled: bool = True
    model: str = ""
    state: str = "pending"
    progress: float | None = None
    downloaded_bytes: int = 0
    total_bytes: int = 0
    detail: str = ""


@router.get("/rerank/status", response_model=RerankerStatusResponse)
async def get_reranker_status_view(
    status: Annotated[Any, resolve(get_reranker_status)],
) -> RerankerStatusResponse:
    """Current state of the reranker model: disabled / pending / downloading / ready / unavailable."""
    return RerankerStatusResponse.model_validate(status.as_dict())
