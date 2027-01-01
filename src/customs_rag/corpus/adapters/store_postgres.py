"""Postgres/pgvector implementation of ``ChunkStore`` and ``CorpusReader``."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, text

from customs_rag.corpus.schemas import (
    ChunkDraft,
    DocumentDraft,
    SnapshotInfo,
    SnapshotSummary,
)

_SNAPSHOT_COLUMNS = (
    "id, dataset_version, schema_version, effective_as_of, sha256, state, "
    "rows_count, chunks_count, manifest, created_at, activated_at"
)
_RUN_COLUMNS = (
    "id, snapshot_id, mode, status, stages, report, error, created_at, "
    "started_at, finished_at, duration_ms"
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False, default=str)


def _as_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, (str, bytes, bytearray)):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _vector(embedding: list[float] | None) -> str | None:
    if embedding is None:
        return None
    return "[" + ",".join(repr(float(value)) for value in embedding) + "]"


def _snapshot_info(row: Any) -> SnapshotInfo:
    effective = row["effective_as_of"]
    return SnapshotInfo(
        id=row["id"],
        dataset_version=row["dataset_version"],
        schema_version=(
            str(row["schema_version"]) if row["schema_version"] is not None else None
        ),
        effective_as_of=_iso(effective) if effective is not None else None,
        sha256=row["sha256"] or "",
        state=row["state"],
        rows_count=int(row["rows_count"] or 0),
        chunks_count=int(row["chunks_count"] or 0),
        manifest=_as_dict(row["manifest"]),
        created_at=_iso(row["created_at"]),
        activated_at=_iso(row["activated_at"]),
    )


def _run_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "run_id": row["id"],
        "snapshot_id": row["snapshot_id"],
        "mode": row["mode"],
        "status": row["status"],
        "stages": _as_dict({"stages": row["stages"]}).get("stages", []),
        "report": _as_dict(row["report"]),
        "rows": int(_as_dict(row["report"]).get("rows") or 0),
        "chunks": int(_as_dict(row["report"]).get("chunks") or 0),
        "quarantined": int(_as_dict(row["report"]).get("quarantined") or 0),
        "error": row["error"],
        "created_at": _iso(row["created_at"]),
        "started_at": _iso(row["started_at"]),
        "finished_at": _iso(row["finished_at"]),
        "duration_ms": int(row["duration_ms"] or 0),
    }


def _chunk_row(row: Any) -> dict[str, Any]:
    return {
        "chunk_id": row["chunk_id"],
        "document_id": row["document_id"],
        "text": row["text"] or "",
        "token_count": int(row["token_count"] or 0),
        "metadata": _as_dict(row["metadata"]),
    }


class PostgresChunkStore:
    """Corpus persistence in Postgres (pgvector + Spanish FTS generated column)."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    # --- runs -------------------------------------------------------------

    def create_run(self, run_id: str, *, mode: str, snapshot_id: str | None = None) -> None:
        now = datetime.now(UTC)
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO ingest_runs (id, snapshot_id, mode, status, stages, created_at, "
                    "started_at) VALUES (:id, :snapshot_id, :mode, 'running', CAST(:stages AS jsonb), "
                    ":now, :now)"
                ),
                {
                    "id": run_id,
                    "snapshot_id": snapshot_id,
                    "mode": mode,
                    "stages": _json([]),
                    "now": now,
                },
            )

    def set_run(self, run_id: str, **fields: Any) -> None:
        allowed = {
            "snapshot_id": "snapshot_id",
            "status": "status",
            "stages": "stages",
            "report": "report",
            "error": "error",
            "finished_at": "finished_at",
            "duration_ms": "duration_ms",
        }
        assignments: list[str] = []
        params: dict[str, Any] = {"id": run_id}
        for key, value in fields.items():
            column = allowed.get(key)
            if column is None:
                continue
            if column in {"stages", "report"}:
                assignments.append(f"{column} = CAST(:{key} AS jsonb)")
                params[key] = _json(value)
            else:
                assignments.append(f"{column} = :{key}")
                params[key] = value
        if not assignments:
            return
        with self.engine.begin() as conn:
            conn.execute(
                text(f"UPDATE ingest_runs SET {', '.join(assignments)} WHERE id = :id"), params
            )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self.engine.begin() as conn:
            row = (
                conn.execute(
                    text(f"SELECT {_RUN_COLUMNS} FROM ingest_runs WHERE id = :id"),
                    {"id": run_id},
                )
                .mappings()
                .first()
            )
        return _run_dict(row) if row is not None else None

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self.engine.begin() as conn:
            rows = (
                conn.execute(
                    text(
                        f"SELECT {_RUN_COLUMNS} FROM ingest_runs "
                        "ORDER BY created_at DESC NULLS LAST, id DESC LIMIT :limit"
                    ),
                    {"limit": int(limit)},
                )
                .mappings()
                .all()
            )
        return [_run_dict(row) for row in rows]

    # --- snapshots --------------------------------------------------------

    def active_snapshot(self) -> SnapshotInfo | None:
        with self.engine.begin() as conn:
            row = (
                conn.execute(
                    text(
                        f"SELECT {_SNAPSHOT_COLUMNS} FROM dataset_snapshots "
                        "WHERE state = 'active' ORDER BY activated_at DESC NULLS LAST LIMIT 1"
                    )
                )
                .mappings()
                .first()
            )
        return _snapshot_info(row) if row is not None else None

    def active_snapshot_id(self) -> str | None:
        active = self.active_snapshot()
        return active.id if active is not None else None

    def snapshot_by_sha(self, sha256: str) -> SnapshotInfo | None:
        with self.engine.begin() as conn:
            row = (
                conn.execute(
                    text(
                        f"SELECT {_SNAPSHOT_COLUMNS} FROM dataset_snapshots "
                        "WHERE sha256 = :sha ORDER BY created_at DESC NULLS LAST LIMIT 1"
                    ),
                    {"sha": sha256},
                )
                .mappings()
                .first()
            )
        return _snapshot_info(row) if row is not None else None

    def create_snapshot(self, info: SnapshotInfo) -> SnapshotInfo:
        """Insert a snapshot row, or update it in place when the id already exists.

        ``IngestionService`` writes a placeholder row (state ``failed``) before the
        pipeline runs and re-creates the same id with manifest counts at index time;
        the in-memory store upserts by key, so Postgres must upsert too.
        """
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO dataset_snapshots (id, dataset_version, schema_version, "
                    "effective_as_of, sha256, source_path, state, manifest, rows_count, "
                    "chunks_count, created_at, activated_at) VALUES (:id, :dataset_version, "
                    ":schema_version, CAST(:effective_as_of AS date), :sha256, :source_path, "
                    ":state, CAST(:manifest AS jsonb), :rows_count, :chunks_count, :created_at, "
                    "CAST(:activated_at AS timestamptz)) "
                    "ON CONFLICT (id) DO UPDATE SET dataset_version = EXCLUDED.dataset_version, "
                    "schema_version = EXCLUDED.schema_version, "
                    "effective_as_of = EXCLUDED.effective_as_of, sha256 = EXCLUDED.sha256, "
                    "source_path = EXCLUDED.source_path, state = EXCLUDED.state, "
                    "manifest = EXCLUDED.manifest, rows_count = EXCLUDED.rows_count, "
                    "chunks_count = EXCLUDED.chunks_count"
                ),
                {
                    "id": info.id,
                    "dataset_version": info.dataset_version,
                    "schema_version": info.schema_version,
                    "effective_as_of": info.effective_as_of,
                    "sha256": info.sha256,
                    "source_path": info.manifest.get("source_path"),
                    "state": info.state,
                    "manifest": _json(info.manifest),
                    "rows_count": info.rows_count,
                    "chunks_count": info.chunks_count,
                    "created_at": info.created_at or datetime.now(UTC),
                    "activated_at": info.activated_at,
                },
            )
        return info

    def mark_snapshot_failed(self, snapshot_id: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE dataset_snapshots SET state = 'failed' "
                    "WHERE id = :id AND state <> 'active'"
                ),
                {"id": snapshot_id},
            )

    def swap_active(self, snapshot_id: str) -> None:
        now = datetime.now(UTC)
        with self.engine.begin() as conn:
            counts = self._counts(conn, snapshot_id)
            conn.execute(
                text(
                    "UPDATE dataset_snapshots SET state = 'superseded' "
                    "WHERE state = 'active' AND id <> :id"
                ),
                {"id": snapshot_id},
            )
            conn.execute(
                text(
                    "UPDATE dataset_snapshots SET state = 'active', activated_at = :now, "
                    "chunks_count = :chunks WHERE id = :id"
                ),
                {"id": snapshot_id, "now": now, "chunks": counts["chunks"]},
            )

    def snapshot_counts(self, snapshot_id: str) -> dict[str, int]:
        with self.engine.begin() as conn:
            return self._counts(conn, snapshot_id)

    @staticmethod
    def _counts(conn: Any, snapshot_id: str) -> dict[str, int]:
        row = conn.execute(
            text(
                "SELECT COUNT(DISTINCT d.id) AS documents, COUNT(c.id) AS chunks "
                "FROM documents d LEFT JOIN chunks c ON c.document_id = d.id "
                "WHERE d.snapshot_id = :id"
            ),
            {"id": snapshot_id},
        ).mappings().first()
        return {
            "documents": int(row["documents"] or 0) if row else 0,
            "chunks": int(row["chunks"] or 0) if row else 0,
        }

    # --- chunks -----------------------------------------------------------

    def replace_chunks(
        self,
        snapshot_id: str,
        documents: list[DocumentDraft],
        chunks: list[ChunkDraft],
    ) -> tuple[int, int]:
        """Make ``snapshot_id`` the sole owner of the ingested document set.

        Document ids are deterministic (``doc_node_<code>``), so a new dataset
        version re-uses the same ids that the previous snapshot owns. Deleting
        only this snapshot's rows and then inserting with ``DO NOTHING`` left the
        new snapshot with zero documents (retrieval returned nothing). Delete
        both this snapshot's leftovers and every incoming id, then upsert the
        rows bound to this snapshot.
        """
        with self.engine.begin() as conn:
            ids = [document.id for document in documents]
            if ids:
                conn.execute(
                    text("DELETE FROM documents WHERE id = ANY(:ids)"), {"ids": ids}
                )
            conn.execute(
                text("DELETE FROM documents WHERE snapshot_id = :id"), {"id": snapshot_id}
            )
            self._insert_documents(conn, snapshot_id, documents)
            self._insert_chunks(conn, chunks)
            counts = self._counts(conn, snapshot_id)
            conn.execute(
                text("UPDATE dataset_snapshots SET chunks_count = :chunks WHERE id = :id"),
                {"id": snapshot_id, "chunks": counts["chunks"]},
            )
        return len(documents), len(chunks)

    def append_chunks(
        self,
        documents: list[DocumentDraft],
        chunks: list[ChunkDraft],
    ) -> tuple[int, int]:
        with self.engine.begin() as conn:
            row = conn.execute(
                text("SELECT id FROM dataset_snapshots WHERE state = 'active' LIMIT 1")
            ).first()
            if row is None:
                raise RuntimeError("append_chunks requires an active snapshot")
            snapshot_id = row[0]
            self._insert_documents(conn, snapshot_id, documents)
            self._insert_chunks(conn, chunks)
            counts = self._counts(conn, snapshot_id)
            conn.execute(
                text("UPDATE dataset_snapshots SET chunks_count = :chunks WHERE id = :id"),
                {"id": snapshot_id, "chunks": counts["chunks"]},
            )
        return len(documents), len(chunks)

    @staticmethod
    def _insert_documents(conn: Any, snapshot_id: str, documents: list[DocumentDraft]) -> None:
        if not documents:
            return
        now = datetime.now(UTC)
        sql = text(
            "INSERT INTO documents (id, snapshot_id, kind, title, source_document_id, "
            "source_url, source_sha256, authority, metadata, created_at) VALUES "
            "(:id, :snapshot_id, :kind, :title, :source_document_id, :source_url, "
            ":source_sha256, :authority, CAST(:metadata AS jsonb), :now) "
            "ON CONFLICT (id) DO UPDATE SET snapshot_id = EXCLUDED.snapshot_id, "
            "kind = EXCLUDED.kind, title = EXCLUDED.title, "
            "source_document_id = EXCLUDED.source_document_id, "
            "source_url = EXCLUDED.source_url, source_sha256 = EXCLUDED.source_sha256, "
            "authority = EXCLUDED.authority, metadata = EXCLUDED.metadata"
        )
        conn.execute(
            sql,
            [
                {
                    "id": document.id,
                    "snapshot_id": snapshot_id,
                    "kind": document.kind,
                    "title": document.title,
                    "source_document_id": document.source_document_id,
                    "source_url": document.source_url,
                    "source_sha256": document.source_sha256,
                    "authority": document.authority,
                    "metadata": _json(document.metadata),
                    "now": now,
                }
                for document in documents
            ],
        )

    @staticmethod
    def _insert_chunks(conn: Any, chunks: list[ChunkDraft]) -> None:
        if not chunks:
            return
        now = datetime.now(UTC)
        sql = text(
            "INSERT INTO chunks (id, document_id, text, token_count, metadata, chunk_hash, "
            "embedding, created_at) VALUES (:id, :document_id, :text, :token_count, "
            "CAST(:metadata AS jsonb), :chunk_hash, CAST(:embedding AS vector), :now) "
            "ON CONFLICT (id) DO UPDATE SET text = EXCLUDED.text, "
            "token_count = EXCLUDED.token_count, metadata = EXCLUDED.metadata, "
            "chunk_hash = EXCLUDED.chunk_hash, embedding = EXCLUDED.embedding"
        )
        conn.execute(
            sql,
            [
                {
                    "id": chunk.id,
                    "document_id": chunk.document_id,
                    "text": chunk.text,
                    "token_count": chunk.token_count,
                    "metadata": _json(chunk.metadata),
                    "chunk_hash": chunk.chunk_hash,
                    "embedding": _vector(chunk.embedding),
                    "now": now,
                }
                for chunk in chunks
            ],
        )

    # --- lexicon ----------------------------------------------------------

    def rebuild_lexicon(self, snapshot_id: str, tokens: set[str]) -> None:
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM corpus_lexicon"))
            if tokens:
                conn.execute(
                    text(
                        "INSERT INTO corpus_lexicon (token, snapshot_id) VALUES (:token, :snapshot_id) "
                        "ON CONFLICT (token) DO UPDATE SET snapshot_id = EXCLUDED.snapshot_id"
                    ),
                    [{"token": token, "snapshot_id": snapshot_id} for token in sorted(tokens)],
                )

    def lexicon(self) -> frozenset[str]:
        with self.engine.begin() as conn:
            rows = conn.execute(
                text(
                    "SELECT l.token FROM corpus_lexicon l WHERE l.snapshot_id = "
                    "(SELECT id FROM dataset_snapshots WHERE state = 'active' LIMIT 1)"
                )
            ).fetchall()
        return frozenset(str(row[0]) for row in rows)

    # --- reader -----------------------------------------------------------

    def get_chunk(self, chunk_id: str) -> dict[str, Any] | None:
        with self.engine.begin() as conn:
            row = (
                conn.execute(
                    text(
                        "SELECT c.id AS chunk_id, c.document_id, c.text, c.token_count, "
                        "c.metadata FROM chunks c JOIN documents d ON d.id = c.document_id "
                        "WHERE c.id = :id AND d.snapshot_id = "
                        "(SELECT id FROM dataset_snapshots WHERE state = 'active' LIMIT 1)"
                    ),
                    {"id": chunk_id},
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        return {
            "chunk_id": row["chunk_id"],
            "document_id": row["document_id"],
            "text": row["text"] or "",
            "token_count": int(row["token_count"] or 0),
            "metadata": _as_dict(row["metadata"]),
        }

    def nom_chunks_for_code(self, code: str, limit: int = 10) -> list[dict[str, Any]]:
        """NOM requirement chunks for a fraction8/code in the active snapshot."""
        with self.engine.begin() as conn:
            rows = (
                conn.execute(
                    text(
                        "SELECT c.id AS chunk_id, c.document_id, c.text, c.token_count, "
                        "c.metadata FROM chunks c JOIN documents d ON d.id = c.document_id "
                        "WHERE d.snapshot_id = "
                        "(SELECT id FROM dataset_snapshots WHERE state = 'active' LIMIT 1) "
                        "AND c.metadata->>'kind' = 'nom_requirement' "
                        "AND (c.metadata->>'code' = :code OR c.metadata->>'fraction8' = :code) "
                        "ORDER BY c.id ASC LIMIT :limit"
                    ),
                    {"code": code, "limit": int(limit)},
                )
                .mappings()
                .all()
            )
        return [_chunk_row(row) for row in rows]

    def national_note_chunks(self, chapter: str, limit: int = 10) -> list[dict[str, Any]]:
        """National-note chunks for a chapter in the active snapshot."""
        with self.engine.begin() as conn:
            rows = (
                conn.execute(
                    text(
                        "SELECT c.id AS chunk_id, c.document_id, c.text, c.token_count, "
                        "c.metadata FROM chunks c JOIN documents d ON d.id = c.document_id "
                        "WHERE d.snapshot_id = "
                        "(SELECT id FROM dataset_snapshots WHERE state = 'active' LIMIT 1) "
                        "AND c.metadata->>'kind' = 'national_note' "
                        "AND c.metadata->>'chapter' = :chapter "
                        "ORDER BY c.id ASC LIMIT :limit"
                    ),
                    {"chapter": chapter, "limit": int(limit)},
                )
                .mappings()
                .all()
            )
        return [_chunk_row(row) for row in rows]

    def active_snapshot_summary(self) -> SnapshotSummary | None:
        active = self.active_snapshot()
        if active is None:
            return None
        manifest = active.manifest or {}
        return SnapshotSummary(
            dataset_version=active.dataset_version,
            schema_version=active.schema_version,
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
