"""Public schemas of the corpus module (chunk contract, reports, snapshot info)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ChunkKind = Literal["tariff_node", "national_note", "nom_requirement", "gir_rule", "uploaded_doc"]
RateKind = Literal["ad_valorem", "exento", "prohibida", "especifica", "compuesta", "desconocida"]

REQUIRED_CHUNK_METADATA_KEYS: tuple[str, ...] = (
    "chunk_id",
    "document_id",
    "kind",
    "strategy",
    "level",
    "code",
    "formatted_code",
    "description",
    "parent_path",
    "igi_text",
    "igi_kind",
    "igi_value",
    "ige_text",
    "ige_kind",
    "ige_value",
    "unit_code",
    "unit_name",
    "ligie_version",
    "dataset_version",
    "record_id",
    "record_hash",
    "source_document_id",
    "source_authority",
    "source_url",
    "source_sha256",
    "source_title",
    "page",
    "section",
    "effective_from",
    "effective_to",
    "rate_effective_from",
    "rate_effective_to",
    "validity_basis",
    "chunk_hash",
    "snapshot_id",
)


class DocumentDraft(BaseModel):
    id: str
    kind: ChunkKind
    title: str
    source_document_id: str | None = None
    source_url: str | None = None
    source_sha256: str | None = None
    authority: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ChunkDraft(BaseModel):
    id: str
    document_id: str
    text: str
    token_count: int
    metadata: dict[str, Any]
    chunk_hash: str
    embedding: list[float] | None = None


class SnapshotInfo(BaseModel):
    id: str
    dataset_version: str | None = None
    schema_version: str | None = None
    effective_as_of: str | None = None
    sha256: str
    state: Literal["active", "superseded", "failed"]
    rows_count: int = 0
    chunks_count: int = 0
    manifest: dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None
    activated_at: str | None = None


class SnapshotSummary(BaseModel):
    dataset_version: str | None
    schema_version: str | None
    effective_as_of: str | None
    rows: int
    notes: int
    nom: int
    gir: int
    state: str
    sha256: str
    chunks: int
    created_at: str | None = None


class StageReport(BaseModel):
    stage: str
    ok: bool
    count_in: int = 0
    count_out: int = 0
    duration_ms: float = 0.0


class IngestReport(BaseModel):
    run_id: str
    status: Literal["queued", "running", "completed", "failed", "unchanged"]
    mode: Literal["replace", "append"]
    snapshot_id: str | None = None
    dataset_version: str | None = None
    rows: int = 0
    chunks: int = 0
    quarantined: int = 0
    discarded: int = 0
    duration_ms: int = 0
    stages: list[StageReport] = Field(default_factory=list)
    error: str | None = None


class UploadedFile(BaseModel):
    filename: str
    content: bytes
