"""Corpus ports (core-owned Protocols) and their data types."""

from __future__ import annotations

from typing import Any, Protocol

from customs_rag.corpus.schemas import ChunkDraft, DocumentDraft, SnapshotInfo


class Embedder(Protocol):
    """Turns texts into fixed-dimension vectors."""

    name: str
    dims: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class ChunkStore(Protocol):
    """Persistence port for corpus documents, chunks and snapshots."""

    def create_run(self, run_id: str, *, mode: str, snapshot_id: str | None = None) -> None: ...

    def set_run(self, run_id: str, **fields: Any) -> None: ...

    def get_run(self, run_id: str) -> dict[str, Any] | None: ...

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]: ...

    def active_snapshot(self) -> SnapshotInfo | None: ...

    def snapshot_by_sha(self, sha256: str) -> SnapshotInfo | None: ...

    def create_snapshot(self, info: SnapshotInfo) -> SnapshotInfo: ...

    def replace_chunks(
        self,
        snapshot_id: str,
        documents: list[DocumentDraft],
        chunks: list[ChunkDraft],
    ) -> tuple[int, int]: ...

    def swap_active(self, snapshot_id: str) -> None: ...

    def mark_snapshot_failed(self, snapshot_id: str) -> None: ...

    def append_chunks(
        self,
        documents: list[DocumentDraft],
        chunks: list[ChunkDraft],
    ) -> tuple[int, int]: ...

    def snapshot_counts(self, snapshot_id: str) -> dict[str, int]: ...

    def rebuild_lexicon(self, snapshot_id: str, tokens: set[str]) -> None: ...


class CorpusReader(Protocol):
    """Read side of the corpus for the API: snapshot summary, chunk lookup, lexicon."""

    def active_snapshot_summary(self) -> Any: ...

    def active_snapshot_id(self) -> str | None: ...

    def get_chunk(self, chunk_id: str) -> Any: ...

    def lexicon(self) -> frozenset[str]: ...

    def nom_chunks_for_code(self, code: str, limit: int = 10) -> list[dict[str, Any]]: ...

    def national_note_chunks(self, chapter: str, limit: int = 10) -> list[dict[str, Any]]: ...
