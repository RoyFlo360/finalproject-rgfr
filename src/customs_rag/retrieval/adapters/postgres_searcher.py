"""Postgres/pgvector implementation of ``ChunkSearcher``."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import Engine, text

from customs_rag.retrieval.ports import ScoredChunk
from customs_rag.shared.config import Settings
from customs_rag.shared.exceptions import RetrievalUnavailableError

_ACTIVE_SNAPSHOT = "(SELECT id FROM dataset_snapshots WHERE state = 'active' LIMIT 1)"
_NUMERIC_IGI = (
    "CASE WHEN (c.metadata->>'igi_value') ~ '^-?[0-9]+(\\.[0-9]+)?$' "
    "THEN (c.metadata->>'igi_value')::float END"
)


def _vector_literal(embedding: list[float]) -> str:
    return "[" + ",".join(repr(float(value)) for value in embedding) + "]"


def _metadata(raw: Any) -> dict[str, Any]:
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, (str, bytes, bytearray)):
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    try:
        return dict(raw)
    except (TypeError, ValueError):
        return {}


def _rate_score(metadata: dict[str, Any]) -> float:
    try:
        return float(metadata.get("igi_value"))
    except (TypeError, ValueError):
        return 0.0


class PostgresChunkSearcher:
    """Hybrid searcher over the active snapshot in Postgres (pgvector + Spanish FTS)."""

    def __init__(self, engine: Engine, settings: Settings) -> None:
        self.engine = engine
        self.settings = settings

    def vector_search(
        self,
        embedding: list[float],
        *,
        limit: int,
        filters: dict[str, Any] | None = None,
    ) -> list[ScoredChunk]:
        params: dict[str, Any] = {"vec": _vector_literal(embedding), "limit": int(limit)}
        filter_sql = ""
        if filters:
            filter_sql = " AND c.metadata @> CAST(:filters AS jsonb)"
            params["filters"] = json.dumps(filters)
        sql = text(
            "SELECT c.id AS chunk_id, c.document_id AS document_id, c.text AS text, "
            "c.metadata AS metadata, "
            "1 - (c.embedding <=> CAST(:vec AS vector)) AS score "
            "FROM chunks c JOIN documents d ON d.id = c.document_id "
            "WHERE c.embedding IS NOT NULL "
            f"AND d.snapshot_id = {_ACTIVE_SNAPSHOT}{filter_sql} "
            "ORDER BY c.embedding <=> CAST(:vec AS vector) "
            "LIMIT :limit"
        )
        ef_search = int(self.settings.HNSW_EF_SEARCH)
        try:
            with self.engine.begin() as conn:
                conn.execute(text(f"SET LOCAL hnsw.ef_search = {ef_search}"))
                rows = conn.execute(sql, params).mappings().all()
        except Exception as exc:  # noqa: BLE001 - wrap every DB failure as domain error
            raise RetrievalUnavailableError("vector search failed") from exc
        return [
            ScoredChunk(
                chunk_id=row["chunk_id"],
                document_id=row["document_id"],
                text=row["text"] or "",
                metadata=_metadata(row["metadata"]),
                score=float(row["score"]),
                vector_score=float(row["score"]),
            )
            for row in rows
        ]

    def lexical_search(
        self,
        query: str,
        *,
        limit: int,
        filters: dict[str, Any] | None = None,
    ) -> list[ScoredChunk]:
        """OR-lexical search over Spanish FTS.

        ``websearch_to_tsquery`` ANDs every term, so a natural-language query
        ("leche en polvo descremada para importar") matched nothing. The query
        is instead expanded to the OR of its Spanish lexemes (accent-folded,
        stop-words dropped by ``to_tsvector``), ranked with ``ts_rank_cd``.
        """
        params: dict[str, Any] = {"q": query, "limit": int(limit)}
        filter_sql = ""
        if filters:
            filter_sql = " AND c.metadata @> CAST(:filters AS jsonb)"
            params["filters"] = json.dumps(filters)
        sql = text(
            "WITH lex AS (SELECT to_tsquery('spanish', array_to_string("
            "tsvector_to_array(to_tsvector('spanish', :q)), ' | ')) AS query) "
            "SELECT c.id AS chunk_id, c.document_id AS document_id, c.text AS text, "
            "c.metadata AS metadata, "
            "ts_rank_cd(c.content_tsv, lex.query) AS score "
            "FROM chunks c JOIN documents d ON d.id = c.document_id, lex "
            f"WHERE c.content_tsv @@ lex.query AND d.snapshot_id = {_ACTIVE_SNAPSHOT}{filter_sql} "
            "ORDER BY score DESC, c.id ASC "
            "LIMIT :limit"
        )
        try:
            with self.engine.begin() as conn:
                rows = conn.execute(sql, params).mappings().all()
        except Exception as exc:  # noqa: BLE001 - wrap every DB failure as domain error
            raise RetrievalUnavailableError("lexical search failed") from exc
        return [
            ScoredChunk(
                chunk_id=row["chunk_id"],
                document_id=row["document_id"],
                text=row["text"] or "",
                metadata=_metadata(row["metadata"]),
                score=float(row["score"]),
                lexical_score=float(row["score"]),
            )
            for row in rows
        ]

    def rate_filter(
        self,
        *,
        igi_kind: str | None = None,
        ige_kind: str | None = None,
        igi_min: float | None = None,
        igi_max: float | None = None,
        limit: int = 20,
    ) -> list[ScoredChunk]:
        clauses = [
            f"d.snapshot_id = {_ACTIVE_SNAPSHOT}",
            "c.metadata->>'kind' = 'tariff_node'",
        ]
        params: dict[str, Any] = {"limit": int(limit)}
        if igi_kind is not None:
            clauses.append("c.metadata->>'igi_kind' = :igi_kind")
            params["igi_kind"] = igi_kind
        if ige_kind is not None:
            clauses.append("c.metadata->>'ige_kind' = :ige_kind")
            params["ige_kind"] = ige_kind
        if igi_min is not None:
            clauses.append(f"{_NUMERIC_IGI} >= :igi_min")
            params["igi_min"] = float(igi_min)
        if igi_max is not None:
            clauses.append(f"{_NUMERIC_IGI} <= :igi_max")
            params["igi_max"] = float(igi_max)
        sql = text(
            "SELECT c.id AS chunk_id, c.document_id AS document_id, c.text AS text, "
            "c.metadata AS metadata "
            "FROM chunks c JOIN documents d ON d.id = c.document_id "
            f"WHERE {' AND '.join(clauses)} "
            "ORDER BY c.metadata->>'code' ASC, c.id ASC "
            "LIMIT :limit"
        )
        try:
            with self.engine.begin() as conn:
                rows = conn.execute(sql, params).mappings().all()
        except Exception as exc:  # noqa: BLE001 - wrap every DB failure as domain error
            raise RetrievalUnavailableError("rate filter search failed") from exc
        hits: list[ScoredChunk] = []
        for row in rows:
            metadata = _metadata(row["metadata"])
            hits.append(
                ScoredChunk(
                    chunk_id=row["chunk_id"],
                    document_id=row["document_id"],
                    text=row["text"] or "",
                    metadata=metadata,
                    score=_rate_score(metadata),
                )
            )
        return hits
