"""POST /v1/reviews/{request_id}: persist a human review decision."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter

from customs_rag.api.deps import resolve
from customs_rag.classification.schemas import ReviewRecord, ReviewRequest
from customs_rag.shared.dependencies import get_classification_repository

router = APIRouter(prefix="/v1", tags=["reviews"])


@router.post(
    "/reviews/{request_id}",
    response_model=ReviewRecord,
    responses={
        404: {"description": "Request id not found"},
        422: {"description": "Invalid review payload"},
    },
)
async def add_review(
    request_id: str,
    body: ReviewRequest,
    repo: Annotated[Any, resolve(get_classification_repository)],
) -> ReviewRecord:
    """Store the reviewer's decision; 404 when ``request_id`` is unknown."""
    return repo.add_review(request_id, body)
