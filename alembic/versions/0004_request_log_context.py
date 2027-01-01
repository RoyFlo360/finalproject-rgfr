"""request_log context: query_text and result_code

Review decisions feed the golden set (spec 020): a reviewed request must carry
its original query text and chosen result code so the exporter can turn it into
a golden-set case. Both columns are nullable and additive.

Revision ID: 0004_request_log_context
Revises: 0003_conversations
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_request_log_context"
down_revision: str | None = "0003_conversations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``query_text`` and ``result_code`` (nullable) to ``request_log``."""
    op.add_column("request_log", sa.Column("query_text", sa.Text(), nullable=True))
    op.add_column("request_log", sa.Column("result_code", sa.Text(), nullable=True))


def downgrade() -> None:
    """Drop both columns; ``batch_alter_table`` keeps SQLite happy."""
    with op.batch_alter_table("request_log") as batch_op:
        batch_op.drop_column("result_code")
        batch_op.drop_column("query_text")
