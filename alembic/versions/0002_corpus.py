"""corpus — dataset snapshots, documents, chunks (pgvector), lexicon and ingest runs

Revision ID: 0002_corpus
Revises: 0001_baseline
Create Date: 2026-12-24
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0002_corpus"
down_revision: str | None = "0001_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _json_type(postgres: bool) -> sa.types.TypeEngine:
    return postgresql.JSONB() if postgres else sa.JSON()


def upgrade() -> None:
    """Create the corpus tables; Postgres gets pgvector, tsvector and GIN/HNSW indexes."""
    postgres = _is_postgres()
    if postgres:
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "dataset_snapshots",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("dataset_version", sa.Text(), nullable=True),
        sa.Column("schema_version", sa.Text(), nullable=True),
        sa.Column("effective_as_of", sa.Date(), nullable=True),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("source_path", sa.Text(), nullable=True),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("manifest", _json_type(postgres), nullable=True),
        sa.Column("rows_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("chunks_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('active', 'superseded', 'failed')", name="ck_dataset_snapshots_state"
        ),
    )

    op.create_table(
        "documents",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column(
            "snapshot_id",
            sa.Text(),
            sa.ForeignKey("dataset_snapshots.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("source_document_id", sa.Text(), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("source_sha256", sa.Text(), nullable=True),
        sa.Column("authority", sa.Text(), nullable=True),
        sa.Column("metadata", _json_type(postgres), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_documents_snapshot_id", "documents", ["snapshot_id"])

    if postgres:
        op.execute(
            """
            CREATE TABLE chunks (
                id text PRIMARY KEY,
                document_id text NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                text text NOT NULL,
                token_count integer NOT NULL DEFAULT 0,
                metadata jsonb,
                chunk_hash text,
                embedding vector(1536),
                content_tsv tsvector GENERATED ALWAYS AS (
                    to_tsvector('spanish', coalesce(text, ''))
                ) STORED,
                created_at timestamptz DEFAULT now()
            )
            """
        )
        op.execute(
            "CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops) "
            "WITH (m = 16, ef_construction = 128)"
        )
        op.execute("CREATE INDEX chunks_metadata_gin ON chunks USING gin (metadata)")
        op.execute("CREATE INDEX chunks_content_tsv_gin ON chunks USING gin (content_tsv)")
        op.create_index("ix_chunks_document_id", "chunks", ["document_id"])
    else:
        op.create_table(
            "chunks",
            sa.Column("id", sa.Text(), primary_key=True),
            sa.Column(
                "document_id",
                sa.Text(),
                sa.ForeignKey("documents.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("metadata", sa.JSON(), nullable=True),
            sa.Column("chunk_hash", sa.Text(), nullable=True),
            sa.Column("embedding", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_chunks_document_id", "chunks", ["document_id"])

    op.create_table(
        "corpus_lexicon",
        sa.Column("token", sa.Text(), primary_key=True),
        sa.Column("snapshot_id", sa.Text(), nullable=True),
    )

    op.create_table(
        "ingest_runs",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("snapshot_id", sa.Text(), nullable=True),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("stages", _json_type(postgres), nullable=True),
        sa.Column("report", _json_type(postgres), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    """Drop the corpus tables in reverse dependency order."""
    for table in ("ingest_runs", "corpus_lexicon", "chunks", "documents", "dataset_snapshots"):
        op.drop_table(table)
