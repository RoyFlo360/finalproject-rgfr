"""GET /v1/chunks/{chunk_id}: look up one indexed chunk from the active snapshot."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter

from customs_rag.api.deps import resolve
from customs_rag.classification.schemas import ChunkResponse
from customs_rag.shared.dependencies import get_corpus_reader
from customs_rag.shared.exceptions import NotFoundError

router = APIRouter(prefix="/v1", tags=["chunks"])

_FIELDS = ("chunk_id", "document_id", "text", "token_count", "metadata")


def _to_chunk(row: Any) -> ChunkResponse:
    """Normalise a chunk that may be a dict, a model or an attribute object."""
    if isinstance(row, ChunkResponse):
        return row
    if isinstance(row, dict):
        return ChunkResponse(**{key: row[key] for key in _FIELDS if key in row})
    return ChunkResponse(**{key: getattr(row, key) for key in _FIELDS})


@router.get(
    "/chunks/{chunk_id}",
    response_model=ChunkResponse,
    responses={404: {"description": "Chunk not found"}},
)
async def get_chunk(
    chunk_id: str,
    reader: Annotated[Any, resolve(get_corpus_reader)],
) -> ChunkResponse:
    """Return the chunk contract fields; 404 when unknown."""
    try:
        row = reader.get_chunk(chunk_id)
    except Exception as exc:  # noqa: BLE001 - an unreachable store must not leak a 500
        raise NotFoundError(f"chunk not found: {chunk_id}") from exc
    if row is None:
        raise NotFoundError(f"chunk not found: {chunk_id}")
    return _to_chunk(row)
