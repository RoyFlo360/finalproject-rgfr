"""Corpus ingestion endpoints: multipart upload, run lookup and run listing."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, Query, UploadFile, status
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from customs_rag.api.deps import resolve
from customs_rag.api.errors import ApiError
from customs_rag.classification.schemas import IngestRunSummary
from customs_rag.corpus.schemas import IngestReport, UploadedFile
from customs_rag.shared.config import Settings, get_settings
from customs_rag.shared.dependencies import get_corpus_store, get_ingestion_service
from customs_rag.shared.exceptions import NotFoundError

router = APIRouter(prefix="/v1", tags=["ingest"])


class IngestList(BaseModel):
    """Response of ``GET /v1/ingest``."""

    runs: list[IngestRunSummary] = Field(default_factory=list)


def _extension(filename: str) -> str:
    lowered = filename.lower()
    index = lowered.rfind(".")
    return lowered[index:] if index >= 0 else ""


def _sanitize(filename: str, allowed: set[str], max_bytes: int) -> UploadedFile:
    """Validate one upload's name, extension and size; raise the matching ApiError."""
    name = filename or ""
    if not name or "/" in name or "\\" in name or ".." in name:
        raise ApiError(422, "unsupported_file", "Nombre de archivo no permitido.")
    if _extension(name) not in allowed:
        raise ApiError(422, "unsupported_file", "Tipo de archivo no permitido.")
    return UploadedFile(filename=name, content=b"")


def _pick(data: dict[str, Any], key: str, default: Any = None) -> Any:
    value = data.get(key)
    return default if value is None else value


def _to_report(row: Any) -> IngestReport:
    """Accept an IngestReport, an object or a dict (flat or with a ``report`` block)."""
    if isinstance(row, IngestReport):
        return row
    if not isinstance(row, dict):
        return IngestReport.model_validate(row)
    report = row.get("report") if isinstance(row.get("report"), dict) else {}
    merged = {**row, **(report or {})}
    return IngestReport(
        run_id=str(_pick(merged, "run_id") or _pick(row, "id") or ""),
        status=_pick(merged, "status", "failed"),
        mode=_pick(merged, "mode", "append"),
        snapshot_id=_pick(merged, "snapshot_id"),
        dataset_version=_pick(merged, "dataset_version"),
        rows=int(_pick(merged, "rows", 0) or 0),
        chunks=int(_pick(merged, "chunks", 0) or 0),
        quarantined=int(_pick(merged, "quarantined", 0) or 0),
        discarded=int(_pick(merged, "discarded", 0) or 0),
        duration_ms=int(_pick(merged, "duration_ms", 0) or 0),
        stages=_pick(merged, "stages", []) or [],
        error=_pick(merged, "error"),
    )


@router.post(
    "/ingest",
    response_model=IngestReport,
    status_code=status.HTTP_201_CREATED,
    responses={
        413: {"description": "File exceeds the size cap"},
        422: {"description": "Unsupported file, invalid mode or invalid request"},
    },
)
async def ingest_upload(
    settings: Annotated[Settings, resolve(get_settings)],
    ingestion: Annotated[Any, resolve(get_ingestion_service)],
    files: Annotated[list[UploadFile], File()],
    mode: Annotated[str, Form()] = "append",
) -> IngestReport:
    """Run an upload (or a snapshot swap for ``.duckdb``) synchronously and return the report."""
    if mode not in {"replace", "append"}:
        raise ApiError(422, "validation_error", "Petición inválida.")
    allowed = settings.allowed_extensions
    max_bytes = int(settings.INGEST_MAX_FILE_MB) * 1024 * 1024
    uploads: list[UploadedFile] = []
    duckdb_bytes: bytes | None = None
    for upload in files:
        name = (upload.filename or "").strip()
        validated = _sanitize(name, allowed, max_bytes)
        payload = await upload.read()
        if len(payload) > max_bytes:
            raise ApiError(
                413, "file_too_large", "El archivo excede el tamaño máximo permitido."
            )
        uploads.append(UploadedFile(filename=validated.filename, content=payload))
        if _extension(validated.filename) == ".duckdb" and duckdb_bytes is None:
            duckdb_bytes = payload

    if duckdb_bytes is not None:
        handle = tempfile.NamedTemporaryFile(suffix=".duckdb", delete=False)
        temp_path = Path(handle.name)
        try:
            handle.write(duckdb_bytes)
            handle.close()
            return await run_in_threadpool(ingestion.run_snapshot, temp_path, mode=mode)
        finally:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
    return await run_in_threadpool(ingestion.run_upload, uploads, mode=mode)


@router.get(
    "/ingest",
    response_model=IngestList,
    responses={422: {"description": "Invalid limit"}},
)
async def list_ingest_runs(
    store: Annotated[Any, resolve(get_corpus_store)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> IngestList:
    """List the most recent ingest runs."""
    rows = await run_in_threadpool(store.list_runs, limit=limit)
    return IngestList(
        runs=[
            IngestRunSummary(
                id=str(_pick(row, "id") or _pick(row, "run_id") or ""),
                mode=str(_pick(row, "mode", "append")),
                status=str(_pick(row, "status", "failed")),
                rows=int(_pick(row, "rows", 0) or 0),
                chunks=int(_pick(row, "chunks", 0) or 0),
                duration_ms=int(_pick(row, "duration_ms", 0) or 0),
                created_at=_pick(row, "created_at"),
            )
            for row in rows
        ]
    )


@router.get(
    "/ingest/{run_id}",
    response_model=IngestReport,
    responses={404: {"description": "Run not found"}},
)
async def get_ingest_run(
    run_id: str,
    store: Annotated[Any, resolve(get_corpus_store)],
) -> IngestReport:
    """Return one ingest run; a ``failed`` run is still 200, unknown ids are 404."""
    row = await run_in_threadpool(store.get_run, run_id)
    if row is None:
        raise NotFoundError(f"ingest run not found: {run_id}")
    return _to_report(row)
