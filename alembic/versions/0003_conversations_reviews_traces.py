"""conversations, conversation_messages, review_decisions, trace_events, request_log

Revision ID: 0003_conversations
Revises: 0002_corpus
Create Date: 2026-12-24
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0003_conversations"
down_revision: str | None = "0002_corpus"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _json_type(postgres: bool) -> sa.types.TypeEngine:
    return postgresql.JSONB() if postgres else sa.JSON()


def upgrade() -> None:
    """Create the conversation, review, trace and request-log tables."""
    postgres = _is_postgres()
    json_type = _json_type(postgres)

    op.create_table(
        "conversations",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("message_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index(
        "ix_conversations_created_at", "conversations", [sa.text("created_at DESC")]
    )

    op.create_table(
        "conversation_messages",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column(
            "conversation_id",
            sa.Text(),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("query_text", sa.Text(), nullable=True),
        sa.Column("request_id", sa.Text(), nullable=True),
        sa.Column("classification_status", sa.Text(), nullable=True),
        sa.Column("confidence_score", sa.Integer(), nullable=True),
        sa.Column("result_code", sa.Text(), nullable=True),
        sa.Column("result_description", sa.Text(), nullable=True),
        sa.Column("answer_json", json_type, nullable=True),
        sa.CheckConstraint("role IN ('user', 'assistant')", name="ck_message_role"),
    )
    op.create_index(
        "ix_conversation_messages_conversation_id",
        "conversation_messages",
        ["conversation_id", "created_at"],
    )

    op.create_table(
        "review_decisions",
        sa.Column("request_id", sa.Text(), primary_key=True),
        sa.Column("reviewer", sa.Text(), nullable=False),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("final_code", sa.Text(), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    if postgres:
        op.execute(
            """
            CREATE TABLE trace_events (
                id bigserial PRIMARY KEY,
                trace_id text NOT NULL,
                request_id text,
                stage text NOT NULL,
                data jsonb,
                created_at timestamptz DEFAULT now()
            )
            """
        )
    else:
        op.create_table(
            "trace_events",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("trace_id", sa.Text(), nullable=False),
            sa.Column("request_id", sa.Text(), nullable=True),
            sa.Column("stage", sa.Text(), nullable=False),
            sa.Column("data", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
    op.create_index("ix_trace_events_trace_id", "trace_events", ["trace_id"])

    op.create_table(
        "request_log",
        sa.Column("request_id", sa.Text(), primary_key=True),
        sa.Column("trace_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade() -> None:
    """Drop the 0003 tables in reverse dependency order."""
    for table in (
        "request_log",
        "trace_events",
        "review_decisions",
        "conversation_messages",
        "conversations",
    ):
        op.drop_table(table)
