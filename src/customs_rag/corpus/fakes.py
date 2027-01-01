"""Deterministic test doubles for the corpus ports: fake embedder and in-memory store."""

from __future__ import annotations

import hashlib
import math
import random
from datetime import UTC, datetime
from typing import Any

from customs_rag.corpus.schemas import (
    ChunkDraft,
    DocumentDraft,
    SnapshotInfo,
    SnapshotSummary,
)


def _now() -> str:
    return datetime.now(UTC).isoformat()


class FakeEmbedder:
    """Deterministic hash-seeded unit vectors; records batch sizes and texts embedded."""

    def __init__(self, dims: int = 1536, name: str = "fake-1536") -> None:
        self.dims = dims
        self.name = name
        self.calls: list[int] = []
        self.texts_embedded = 0

    def _vector(self, text: str) -> list[float]:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        seed = int.from_bytes(digest[:8], "big")
        rng = random.Random(seed)
        values = [rng.uniform(-1.0, 1.0) for _ in range(self.dims)]
        norm = math.sqrt(sum(value * value for value in values)) or 1.0
        return [value / norm for value in values]

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(len(texts))
        self.texts_embedded += len(texts)
        return [self._vector(text) for text in texts]


class InMemoryChunkStore:
    """In-memory implementation of ``ChunkStore`` and ``CorpusReader`` for tests."""

    def __init__(self) -> None:
        self.snapshots: dict[str, SnapshotInfo] = {}
        self.documents: dict[str, DocumentDraft] = {}
        self.chunks: dict[str, ChunkDraft] = {}
        self.runs: dict[str, dict[str, Any]] = {}
        self._doc_snapshot: dict[str, str] = {}
        self._lexicons: dict[str, set[str]] = {}

    # --- runs -------------------------------------------------------------

    def create_run(self, run_id: str, *, mode: str, snapshot_id: str | None = None) -> None:
        now = _now()
        self.runs[run_id] = {
            "id": run_id,
            "run_id": run_id,
            "mode": mode,
            "status": "running",
            "snapshot_id": snapshot_id,
            "rows": 0,
            "chunks": 0,
            "duration_ms": 0,
            "stages": [],
            "report": None,
            "error": None,
            "created_at": now,
            "started_at": now,
            "finished_at": None,
        }

    def set_run(self, run_id: str, **fields: Any) -> None:
        run = self.runs.get(run_id)
        if run is None:
            run = {"id": run_id, "run_id": run_id, "created_at": _now()}
            self.runs[run_id] = run
        run.update(fields)

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        run = self.runs.get(run_id)
        return dict(run) if run is not None else None

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        runs = sorted(self.runs.values(), key=lambda item: item.get("created_at") or "", reverse=True)
        keys = ("id", "mode", "status", "rows", "chunks", "duration_ms", "created_at")
        return [{key: run.get(key) for key in keys} for run in runs[:limit]]

    # --- snapshots --------------------------------------------------------

    def active_snapshot(self) -> SnapshotInfo | None:
        for snapshot in self.snapshots.values():
            if snapshot.state == "active":
                return snapshot
        return None

    def active_snapshot_id(self) -> str | None:
        active = self.active_snapshot()
        return active.id if active is not None else None

    def snapshot_by_sha(self, sha256: str) -> SnapshotInfo | None:
        for snapshot in self.snapshots.values():
            if snapshot.sha256 == sha256:
                return snapshot
        return None

    def create_snapshot(self, info: SnapshotInfo) -> SnapshotInfo:
        self.snapshots[info.id] = info
        return info

    def mark_snapshot_failed(self, snapshot_id: str) -> None:
        snapshot = self.snapshots.get(snapshot_id)
        if snapshot is not None and snapshot.state != "active":
            self.snapshots[snapshot_id] = snapshot.model_copy(
                update={"state": "failed", "activated_at": None}
            )

    def swap_active(self, snapshot_id: str) -> None:
        target = self.snapshots.get(snapshot_id)
        if target is None:
            return
        for existing_id, snapshot in list(self.snapshots.items()):
            if existing_id != snapshot_id and snapshot.state == "active":
                self.snapshots[existing_id] = snapshot.model_copy(update={"state": "superseded"})
        counts = self.snapshot_counts(snapshot_id)
        self.snapshots[snapshot_id] = target.model_copy(
            update={
                "state": "active",
                "activated_at": _now(),
                "chunks_count": counts["chunks"],
            }
        )

    def snapshot_counts(self, snapshot_id: str) -> dict[str, int]:
        document_ids = {
            doc_id for doc_id, owner in self._doc_snapshot.items() if owner == snapshot_id
        }
        chunk_count = sum(
            1 for chunk in self.chunks.values() if chunk.document_id in document_ids
        )
        return {"documents": len(document_ids), "chunks": chunk_count}

    # --- chunks -----------------------------------------------------------

    def replace_chunks(
        self,
        snapshot_id: str,
        documents: list[DocumentDraft],
        chunks: list[ChunkDraft],
    ) -> tuple[int, int]:
        previous_ids = {
            doc_id for doc_id, owner in self._doc_snapshot.items() if owner == snapshot_id
        }
        for doc_id in previous_ids:
            self.documents.pop(doc_id, None)
            self._doc_snapshot.pop(doc_id, None)
        for chunk_id in [cid for cid, chunk in self.chunks.items() if chunk.document_id in previous_ids]:
            self.chunks.pop(chunk_id, None)
        for document in documents:
            self.documents[document.id] = document
            self._doc_snapshot[document.id] = snapshot_id
        for chunk in chunks:
            self.chunks[chunk.id] = chunk
            self._doc_snapshot.setdefault(chunk.document_id, snapshot_id)
        counts = self.snapshot_counts(snapshot_id)
        snapshot = self.snapshots.get(snapshot_id)
        if snapshot is not None:
            self.snapshots[snapshot_id] = snapshot.model_copy(
                update={"chunks_count": counts["chunks"]}
            )
        return len(documents), len(chunks)

    def append_chunks(
        self,
        documents: list[DocumentDraft],
        chunks: list[ChunkDraft],
    ) -> tuple[int, int]:
        snapshot_id = self.active_snapshot_id()
        if snapshot_id is None:
            raise RuntimeError("append_chunks requires an active snapshot")
        for document in documents:
            self.documents[document.id] = document
            self._doc_snapshot[document.id] = snapshot_id
        for chunk in chunks:
            self.chunks[chunk.id] = chunk
            self._doc_snapshot.setdefault(chunk.document_id, snapshot_id)
        counts = self.snapshot_counts(snapshot_id)
        snapshot = self.snapshots.get(snapshot_id)
        if snapshot is not None:
            self.snapshots[snapshot_id] = snapshot.model_copy(
                update={"chunks_count": counts["chunks"]}
            )
        return len(documents), len(chunks)

    # --- lexicon ----------------------------------------------------------

    def rebuild_lexicon(self, snapshot_id: str, tokens: set[str]) -> None:
        self._lexicons[snapshot_id] = set(tokens)

    def lexicon(self) -> frozenset[str]:
        active_id = self.active_snapshot_id()
        if active_id is None:
            return frozenset()
        return frozenset(self._lexicons.get(active_id, set()))

    # --- reader -----------------------------------------------------------

    def get_chunk(self, chunk_id: str) -> dict[str, Any] | None:
        chunk = self.chunks.get(chunk_id)
        if chunk is None:
            return None
        return {
            "chunk_id": chunk.id,
            "document_id": chunk.document_id,
            "text": chunk.text,
            "token_count": chunk.token_count,
            "metadata": dict(chunk.metadata),
        }

    def nom_chunks_for_code(self, code: str, limit: int = 10) -> list[dict[str, Any]]:
        rows = [
            chunk
            for chunk in self.chunks.values()
            if chunk.metadata.get("kind") == "nom_requirement"
            and (
                str(chunk.metadata.get("code") or "") == code
                or str(chunk.metadata.get("fraction8") or "") == code
            )
        ]
        rows.sort(key=lambda chunk: chunk.id)
        return [self.get_chunk(chunk.id) for chunk in rows[:limit]]  # type: ignore[misc]

    def national_note_chunks(self, chapter: str, limit: int = 10) -> list[dict[str, Any]]:
        rows = [
            chunk
            for chunk in self.chunks.values()
            if chunk.metadata.get("kind") == "national_note"
            and str(chunk.metadata.get("chapter") or "") == chapter
        ]
        rows.sort(key=lambda chunk: (str(chunk.metadata.get("note_number") or ""), chunk.id))
        return [self.get_chunk(chunk.id) for chunk in rows[:limit]]  # type: ignore[misc]

    def active_snapshot_summary(self) -> SnapshotSummary | None:
        active = self.active_snapshot()
        if active is None:
            return None
        manifest = active.manifest or {}
        return SnapshotSummary(
            dataset_version=active.dataset_version,
            schema_version=(
                str(active.schema_version) if active.schema_version is not None else None
            ),
            effective_as_of=active.effective_as_of,
            rows=int(active.rows_count or 0),
            notes=int(manifest.get("notes") or 0),
            nom=int(manifest.get("nom") or 0),
            gir=int(manifest.get("gir") or 0),
            state=active.state,
            sha256=active.sha256,
            chunks=int(active.chunks_count or 0),
            created_at=active.created_at,
        )
