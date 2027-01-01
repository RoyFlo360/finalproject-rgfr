"""GET /v1/snapshot: the active corpus snapshot summary."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter

from customs_rag.api.deps import resolve
from customs_rag.corpus.schemas import SnapshotSummary
from customs_rag.shared.dependencies import get_corpus_reader
from customs_rag.shared.exceptions import NotFoundError

router = APIRouter(prefix="/v1", tags=["snapshot"])


@router.get(
    "/snapshot",
    response_model=SnapshotSummary,
    responses={404: {"description": "No active snapshot"}},
)
async def get_snapshot(
    reader: Annotated[Any, resolve(get_corpus_reader)],
) -> SnapshotSummary:
    """Return the active snapshot summary; 404 while no snapshot is active."""
    summary = reader.active_snapshot_summary()
    if summary is None:
        raise NotFoundError("no active snapshot")
    if isinstance(summary, SnapshotSummary):
        return summary
    return SnapshotSummary.model_validate(summary)
