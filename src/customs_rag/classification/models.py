"""SQLAlchemy Core tables for conversations, messages, reviews, traces and request log.

Not used for DDL (Alembic owns the schema); they document the shapes and let
``Base.metadata`` stay meaningful for future autogenerate runs.
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Table,
    Text,
    func,
)

from customs_rag.shared.database import Base

conversations = Table(
    "conversations",
    Base.metadata,
    Column("id", Text, primary_key=True),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=True),
    Column("title", Text, nullable=True),
    Column("message_count", Integer, nullable=False, server_default="0"),
)
Index("ix_conversations_created_at", conversations.c.created_at.desc())

conversation_messages = Table(
    "conversation_messages",
    Base.metadata,
    Column("id", Text, primary_key=True),
    Column(
        "conversation_id",
        Text,
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    Column("role", Text, nullable=False),
    Column("query_text", Text, nullable=True),
    Column("request_id", Text, nullable=True),
    Column("classification_status", Text, nullable=True),
    Column("confidence_score", Integer, nullable=True),
    Column("result_code", Text, nullable=True),
    Column("result_description", Text, nullable=True),
    Column("answer_json", Text, nullable=True),
)
Index("ix_conversation_messages_conversation_id", conversation_messages.c.conversation_id)

review_decisions = Table(
    "review_decisions",
    Base.metadata,
    Column("request_id", Text, primary_key=True),
    Column("reviewer", Text, nullable=False),
    Column("decision", Text, nullable=False),
    Column("final_code", Text, nullable=True),
    Column("comment", Text, nullable=True),
    Column("reviewed_at", DateTime(timezone=True), server_default=func.now()),
)

trace_events = Table(
    "trace_events",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("trace_id", Text, nullable=False),
    Column("request_id", Text, nullable=True),
    Column("stage", Text, nullable=False),
    Column("data", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
)
Index("ix_trace_events_trace_id", trace_events.c.trace_id)

request_log = Table(
    "request_log",
    Base.metadata,
    Column("request_id", Text, primary_key=True),
    Column("trace_id", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
)

__all__ = [
    "conversation_messages",
    "conversations",
    "request_log",
    "review_decisions",
    "trace_events",
]
