"""PostgresClassificationRepository: conversations, messages, reviews and traces.

Mirrors ``FakeClassificationRepository``. Raw SQL via ``sqlalchemy.text()`` so
the same code runs on Postgres and SQLite in tests.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import Engine, text

from customs_rag.classification.schemas import (
    ClassificationResponse,
    ConversationCreated,
    ConversationDetail,
    ConversationMessage,
    ConversationSummary,
    ReviewRecord,
    ReviewRequest,
    TraceEventOut,
    TraceResponse,
)
from customs_rag.shared.exceptions import NotFoundError

_ISO = "%Y-%m-%dT%H:%M:%S"


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:16]}"


def _name(moment: datetime) -> str:
    return moment.strftime("%d/%m/%Y %H:%M")


def _iso(moment: datetime | str | None) -> str | None:
    if moment is None:
        return None
    if isinstance(moment, str):
        return moment
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.isoformat(timespec="seconds")


def _parse_ts(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
            return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
        except ValueError:
            pass
    return datetime.now(UTC)


def _decode(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, dict):
        return value
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8")
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
            return decoded if isinstance(decoded, dict) else None
        except ValueError:
            return None
    return None


def _message(
    message_id: str,
    role: str,
    moment: datetime | str | None,
    query_text: str | None = None,
    request_id: str | None = None,
    classification_status: str | None = None,
    confidence_score: int | None = None,
    result_code: str | None = None,
    result_description: str | None = None,
    answer_json: dict[str, Any] | None = None,
) -> ConversationMessage:
    return ConversationMessage(
        id=message_id,
        role="user" if role == "user" else "assistant",
        created_at=_iso(moment) or "",
        query_text=query_text,
        request_id=request_id,
        classification_status=classification_status,
        confidence_score=confidence_score,
        result_code=result_code,
        result_description=result_description,
        answer_json=answer_json,
    )


def build_trace_sink(engine: Engine, *, fake: bool = False, settings: Any = None):
    """Trace sink wiring: Postgres under real LLMs, Noop under LLM_FAKE.

    When ``settings.AGENT_TRACE_LOG_ENABLED`` is true the selected sink is wrapped
    in ``AgentTraceSink`` so every classification call also writes one
    ``<level>-<timestamp>.txt`` report under ``settings.agent_trace_log_dir``.
    """
    from customs_rag.observability.agent_trace import AgentTraceSink
    from customs_rag.observability.trace_sink import NoopTraceSink, PostgresTraceSink

    backend = None if fake else PostgresTraceSink(engine)
    if settings is not None and settings.AGENT_TRACE_LOG_ENABLED:
        return AgentTraceSink(settings.agent_trace_log_dir, downstream=backend)
    return backend if backend is not None else NoopTraceSink()


class PostgresClassificationRepository:
    """SQL implementation of the classification repository port."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    # --- conversations ------------------------------------------------------

    def create_conversation(self, created_at: datetime | None = None) -> ConversationCreated:
        """Insert an empty conversation and return its created record."""
        moment = created_at or datetime.now(UTC)
        conversation_id = _new_id("conv")
        name = _name(moment)
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO conversations (id, created_at, updated_at, title, message_count) "
                    "VALUES (:id, :created_at, :created_at, NULL, 0)"
                ),
                {"id": conversation_id, "created_at": moment},
            )
        return ConversationCreated(
            id=conversation_id, created_at=_iso(moment) or "", name=name
        )

    def list_conversations(self, days: int = 7) -> list[ConversationSummary]:
        """Conversations created within the last ``days`` days, newest first."""
        cutoff = datetime.now(UTC) - timedelta(days=days)
        with self.engine.begin() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, created_at, message_count FROM conversations "
                    "WHERE created_at >= :cutoff ORDER BY created_at DESC, id DESC"
                ),
                {"cutoff": cutoff},
            ).mappings().all()
        return [
            ConversationSummary(
                id=str(row["id"]),
                name=_name(_parse_ts(row["created_at"])),
                created_at=_iso(row["created_at"]) or "",
                message_count=int(row["message_count"] or 0),
            )
            for row in rows
        ]

    def get_conversation(self, conversation_id: str | None = None) -> ConversationDetail | None:
        """Conversation detail with its messages, or ``None`` when unknown."""
        if conversation_id is None:
            return None
        try:
            with self.engine.begin() as conn:
                row = conn.execute(
                    text(
                        "SELECT id, created_at, message_count FROM conversations WHERE id = :id"
                    ),
                    {"id": conversation_id},
                ).mappings().first()
                if row is None:
                    return None
                messages = conn.execute(
                    text(
                        "SELECT id, role, created_at, query_text, request_id, "
                        "classification_status, confidence_score, result_code, "
                        "result_description, answer_json FROM conversation_messages "
                        "WHERE conversation_id = :id "
                        "ORDER BY created_at ASC, "
                        "CASE role WHEN 'user' THEN 0 ELSE 1 END, id ASC"
                    ),
                    {"id": conversation_id},
                ).mappings().all()
        except Exception:  # noqa: BLE001 - unknown/malformed ids are a 404, never a 500
            return None
        return ConversationDetail(
            id=str(row["id"]),
            created_at=_iso(row["created_at"]) or "",
            name=_name(_parse_ts(row["created_at"])),
            message_count=int(row["message_count"] or 0),
            messages=[
                _message(
                    message_id=str(message["id"]),
                    role=str(message["role"]),
                    moment=message["created_at"],
                    query_text=message["query_text"],
                    request_id=message["request_id"],
                    classification_status=message["classification_status"],
                    confidence_score=message["confidence_score"],
                    result_code=message["result_code"],
                    result_description=message["result_description"],
                    answer_json=_decode(message["answer_json"]),
                )
                for message in messages
            ],
        )

    def add_exchange(
        self,
        conversation_id: str,
        query_text: str,
        answer: ClassificationResponse,
    ) -> tuple[ConversationMessage, ConversationMessage]:
        """Insert user + assistant messages and bump ``message_count`` in one transaction."""
        now = datetime.now(UTC)
        assistant_ts = now + timedelta(microseconds=1)
        user_id = _new_id("msg")
        assistant_id = _new_id("msg")
        score = answer.confidence.score if answer.confidence is not None else None
        confidence_score = round(score * 100) if score is not None else None
        result_code = answer.result.code if answer.result is not None else None
        result_description = (
            answer.result.description if answer.result is not None else None
        )
        answer_json = answer.model_dump(mode="json")
        with self.engine.begin() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM conversations WHERE id = :id"),
                {"id": conversation_id},
            ).first()
            if exists is None:
                raise NotFoundError(f"conversation not found: {conversation_id}")
            conn.execute(
                text(
                    "INSERT INTO conversation_messages (id, conversation_id, created_at, role, "
                    "query_text) VALUES (:id, :conversation_id, :created_at, 'user', :query_text)"
                ),
                {
                    "id": user_id,
                    "conversation_id": conversation_id,
                    "created_at": now,
                    "query_text": query_text,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO conversation_messages (id, conversation_id, created_at, role, "
                    "request_id, classification_status, confidence_score, result_code, "
                    "result_description, answer_json) VALUES (:id, :conversation_id, "
                    ":created_at, 'assistant', :request_id, :classification_status, "
                    ":confidence_score, :result_code, :result_description, :answer_json)"
                ),
                {
                    "id": assistant_id,
                    "conversation_id": conversation_id,
                    "created_at": assistant_ts,
                    "request_id": answer.request_id,
                    "classification_status": answer.status,
                    "confidence_score": confidence_score,
                    "result_code": result_code,
                    "result_description": result_description,
                    "answer_json": json.dumps(answer_json, ensure_ascii=False, default=str),
                },
            )
            conn.execute(
                text(
                    "UPDATE conversations SET message_count = message_count + 2, "
                    "updated_at = :now WHERE id = :id"
                ),
                {"now": now, "id": conversation_id},
            )
        user_message = _message(user_id, "user", now, query_text=query_text)
        assistant_message = _message(
            assistant_id,
            "assistant",
            assistant_ts,
            request_id=answer.request_id,
            classification_status=answer.status,
            confidence_score=confidence_score,
            result_code=result_code,
            result_description=result_description,
            answer_json=answer_json,
        )
        return user_message, assistant_message

    # --- request log, reviews, traces ---------------------------------------

    def record_request(
        self,
        request_id: str,
        trace_id: str,
        status: str,
        *,
        query_text: str | None = None,
        result_code: str | None = None,
    ) -> None:
        """Record ``(request_id, trace_id, status, query_text, result_code)``.

        The insert writes both context columns. The update branch sets each one
        only when provided, so a replay without context never clears a value
        already recorded (spec 020).
        """
        now = datetime.now(UTC)
        with self.engine.begin() as conn:
            existing = conn.execute(
                text("SELECT 1 FROM request_log WHERE request_id = :request_id"),
                {"request_id": request_id},
            ).first()
            if existing is None:
                conn.execute(
                    text(
                        "INSERT INTO request_log "
                        "(request_id, trace_id, status, created_at, query_text, result_code) "
                        "VALUES (:request_id, :trace_id, :status, :created_at, "
                        ":query_text, :result_code)"
                    ),
                    {
                        "request_id": request_id,
                        "trace_id": trace_id,
                        "status": status,
                        "created_at": now,
                        "query_text": query_text,
                        "result_code": result_code,
                    },
                )
            else:
                conn.execute(
                    text(
                        "UPDATE request_log SET trace_id = :trace_id, status = :status, "
                        "query_text = COALESCE(:query_text, query_text), "
                        "result_code = COALESCE(:result_code, result_code) "
                        "WHERE request_id = :request_id"
                    ),
                    {
                        "request_id": request_id,
                        "trace_id": trace_id,
                        "status": status,
                        "query_text": query_text,
                        "result_code": result_code,
                    },
                )

    def add_review(self, request_id: str, request: ReviewRequest) -> ReviewRecord:
        """Store a review; ``NotFoundError`` when ``request_id`` is not in request_log."""
        now = datetime.now(UTC)
        with self.engine.begin() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM request_log WHERE request_id = :request_id"),
                {"request_id": request_id},
            ).first()
            if exists is None:
                raise NotFoundError(f"request not found: {request_id}")
            conn.execute(
                text(
                    "INSERT INTO review_decisions (request_id, reviewer, decision, final_code, "
                    "comment, reviewed_at) VALUES (:request_id, :reviewer, :decision, "
                    ":final_code, :comment, :reviewed_at)"
                ),
                {
                    "request_id": request_id,
                    "reviewer": request.reviewer,
                    "decision": request.decision,
                    "final_code": request.final_code,
                    "comment": request.comment,
                    "reviewed_at": now,
                },
            )
        return ReviewRecord(
            request_id=request_id,
            reviewer=request.reviewer,
            decision=request.decision,
            final_code=request.final_code,
            comment=request.comment,
            reviewed_at=_iso(now) or "",
        )

    def get_trace(self, trace_id: str) -> TraceResponse | None:
        """Trace events for ``trace_id``, or ``None`` when no event exists.

        Looks at ``trace_events`` directly: a refused request (422
        ``out_of_scope``) records a ``scope_gate`` trace row but no
        ``request_log`` entry, and plan §4.14 says refusals stay traceable.
        """
        try:
            with self.engine.begin() as conn:
                rows = conn.execute(
                    text(
                        "SELECT stage, data, created_at FROM trace_events "
                        "WHERE trace_id = :trace_id ORDER BY id ASC"
                    ),
                    {"trace_id": trace_id},
                ).mappings().all()
        except Exception:  # noqa: BLE001 - unknown/malformed ids are a 404, never a 500
            return None
        if not rows:
            return None
        return TraceResponse(
            trace_id=trace_id,
            events=[
                TraceEventOut(
                    stage=str(row["stage"]),
                    at=_iso(row["created_at"]),
                    data=_decode(row["data"]) or {},
                )
                for row in rows
            ],
        )
