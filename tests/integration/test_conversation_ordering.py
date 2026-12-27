"""Regression tests: conversation messages must come back in exchange order.

Symptom (2026-12-27): the UI showed «Sin respuesta registrada para esta
consulta.» for a fresh consult because the user and assistant rows shared one
``created_at`` and the tie-break ``id ASC`` (random ``msg_<uuid>``) could sort
the assistant before the user.

Hermetic: a temporary SQLite database built with ``alembic upgrade head``; no
Postgres, no network.
"""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, text

from alembic import command
from customs_rag.classification.repository import PostgresClassificationRepository
from customs_rag.classification.schemas import ClassificationResponse

ROOT = Path(__file__).resolve().parents[2]


def _repo(tmp_path: Path) -> PostgresClassificationRepository:
    url = f"sqlite:///{(tmp_path / 'ordering.db').as_posix()}"
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", url)
    config.attributes["configure_logger"] = False
    command.upgrade(config, "head")
    return PostgresClassificationRepository(create_engine(url))


def _answer(status: str = "abstained") -> ClassificationResponse:
    return ClassificationResponse(
        request_id="req_ordering_0001",
        trace_id="tr_ordering_0001",
        status=status,
        abstained=status != "answered",
    )


def test_same_timestamp_rows_return_user_before_assistant(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    conversation = repo.create_conversation()
    with repo.engine.begin() as conn:
        for message_id, role in (
            ("msg_0000000000000001", "assistant"),
            ("msg_ffffffffffffffff", "user"),
        ):
            conn.execute(
                text(
                    "INSERT INTO conversation_messages "
                    "(id, conversation_id, created_at, role, query_text) "
                    "VALUES (:id, :conversation_id, :created_at, :role, :query_text)"
                ),
                {
                    "id": message_id,
                    "conversation_id": conversation.id,
                    "created_at": "2026-12-27 15:14:00.722199+00:00",
                    "role": role,
                    "query_text": "OnePlus 13" if role == "user" else None,
                },
            )
    detail = repo.get_conversation(conversation.id)
    assert detail is not None
    assert [message.role for message in detail.messages] == ["user", "assistant"]


def test_add_exchange_stores_assistant_after_user_and_returns_them_in_order(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    conversation = repo.create_conversation()
    repo.add_exchange(conversation.id, "OnePlus 13", _answer())
    with repo.engine.begin() as conn:
        rows = conn.execute(
            text(
                "SELECT role, created_at FROM conversation_messages "
                "WHERE conversation_id = :id ORDER BY created_at ASC, "
                "CASE role WHEN 'user' THEN 0 ELSE 1 END, id ASC"
            ),
            {"id": conversation.id},
        ).all()
    assert [row[0] for row in rows] == ["user", "assistant"]
    assert str(rows[1][1]) > str(rows[0][1])
    detail = repo.get_conversation(conversation.id)
    assert detail is not None
    assert [message.role for message in detail.messages] == ["user", "assistant"]
