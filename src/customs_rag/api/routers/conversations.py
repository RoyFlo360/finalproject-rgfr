"""Conversations and messages: server-side chat persistence (plan §4.15)."""

from __future__ import annotations

from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Query, Request, status

from customs_rag.api.agent_trace import mark_classification
from customs_rag.api.deps import resolve
from customs_rag.classification.schemas import (
    ClassificationRequest,
    ConversationCreated,
    ConversationDetail,
    ConversationList,
    PostMessageRequest,
    PostMessageResponse,
)
from customs_rag.shared.dependencies import (
    get_classification_repository,
    get_classification_service,
)
from customs_rag.shared.exceptions import NotFoundError

router = APIRouter(prefix="/v1", tags=["conversations"])
log = structlog.get_logger()


def _record(
    repo: Any,
    request_id: str,
    trace_id: str,
    status: str,
    *,
    query_text: str | None = None,
    result_code: str | None = None,
) -> None:
    """Write the request_log row; failing to record must never break the response."""
    try:
        repo.record_request(
            request_id, trace_id, status, query_text=query_text, result_code=result_code
        )
    except Exception as exc:  # noqa: BLE001 - logging is best effort
        log.warning("request_log_failed", error_type=type(exc).__name__)


@router.post(
    "/conversations",
    response_model=ConversationCreated,
    status_code=status.HTTP_201_CREATED,
    responses={422: {"description": "Invalid request"}},
)
async def create_conversation(
    repo: Annotated[Any, resolve(get_classification_repository)],
) -> ConversationCreated:
    """Create an empty conversation with a server-formatted name."""
    return repo.create_conversation()


@router.get(
    "/conversations",
    response_model=ConversationList,
    responses={422: {"description": "Invalid days window"}},
)
async def list_conversations(
    repo: Annotated[Any, resolve(get_classification_repository)],
    days: Annotated[int, Query(ge=1, le=90)] = 7,
) -> ConversationList:
    """List conversations created within the last ``days`` days, newest first."""
    return ConversationList(conversations=repo.list_conversations(days), days=days)


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetail,
    responses={404: {"description": "Conversation not found"}},
)
async def get_conversation(
    conversation_id: str,
    repo: Annotated[Any, resolve(get_classification_repository)],
) -> ConversationDetail:
    """Return one conversation with its messages; 404 when unknown."""
    detail = repo.get_conversation(conversation_id)
    if detail is None:
        raise NotFoundError(f"conversation not found: {conversation_id}")
    return detail


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=PostMessageResponse,
    responses={
        404: {"description": "Conversation not found"},
        422: {"description": "Query too short, out of scope or invalid request"},
    },
)
async def post_message(
    request: Request,
    conversation_id: str,
    body: PostMessageRequest,
    service: Annotated[Any, resolve(get_classification_service)],
    repo: Annotated[Any, resolve(get_classification_repository)],
) -> PostMessageResponse:
    """Classify the query and persist the user/assistant exchange atomically."""
    if repo.get_conversation(conversation_id) is None:
        raise NotFoundError(f"conversation not found: {conversation_id}")
    state = request.state
    classification = ClassificationRequest(
        query=body.query, idempotency_key=body.idempotency_key
    )
    answer = service.classify(
        classification, request_id=state.request_id, trace_id=state.trace_id
    )
    mark_classification(request, answer)
    user_message, assistant_message = repo.add_exchange(conversation_id, body.query, answer)
    _record(
        repo,
        answer.request_id,
        answer.trace_id,
        answer.status,
        query_text=body.query,
        result_code=answer.result.code if answer.result is not None else None,
    )
    return PostMessageResponse(
        user_message=user_message, assistant_message=assistant_message, answer=answer
    )
