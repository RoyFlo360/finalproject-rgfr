"""Deterministic test doubles for the classification ports (LLM client, repository)."""

from __future__ import annotations

import re
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from customs_rag.classification.ports import AgentTurnResult, LLMResult, ToolCallRequest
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
from customs_rag.shared.exceptions import LLMUnavailableError, NotFoundError
from customs_rag.shared.text import fold_text

_SUMMARY = "Sugerencia basada en la evidencia recuperada."
_CHUNK_ID_RE = re.compile(r"\[(chunk_[A-Za-z0-9_]+)\]")
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _extract_query(user: str) -> str:
    lines = [line.strip() for line in user.splitlines()]
    for index, line in enumerate(lines):
        if line.lower().startswith("consulta del usuario"):
            for candidate in lines[index + 1 :]:
                if candidate:
                    return candidate
    for line in lines:
        if line:
            return line
    return ""


class FakeLLMClient:
    """Scriptable LLMClient double: deterministic payloads, counters, optional failures."""

    def __init__(
        self,
        script: dict[str, dict[str, Any]] | None = None,
        raise_on: set[str] | None = None,
        tool_script: list[dict[str, Any]] | None = None,
    ) -> None:
        self.script = dict(script or {})
        self.raise_on: set[str] = set(raise_on or ())
        self.tool_script: list[dict[str, Any]] = list(tool_script or [])
        self.calls = 0
        self.scope_calls = 0
        self.reformulate_calls = 0
        self.classify_calls = 0
        self.agent_calls = 0
        self.last_prompts: list[tuple[str, str]] = []
        self.last_max_tokens: dict[str, int] = {}
        self.last_timeouts: dict[str, float | None] = {}
        self.last_tools: list[dict[str, Any]] = []

    def call_structured(
        self,
        *,
        system: str,
        user: str,
        schema: dict[str, Any],
        schema_name: str,
        max_tokens: int,
        temperature: float = 0.0,
        timeout: float | None = None,
    ) -> LLMResult:
        self.calls += 1
        self.last_max_tokens[schema_name] = max_tokens
        self.last_timeouts[schema_name] = timeout
        if schema_name == "scope_gate":
            self.scope_calls += 1
        elif schema_name == "query_reformulation":
            self.reformulate_calls += 1
        elif schema_name == "classification":
            self.classify_calls += 1
        self.last_prompts.append((system, user))
        if schema_name in self.raise_on:
            raise LLMUnavailableError(f"fake llm unavailable for {schema_name}")
        if schema_name in self.script:
            content = deepcopy(self.script[schema_name])
        else:
            content = self._default_payload(schema_name, user)
        return LLMResult(
            content=content,
            model="fake-llm",
            tokens_in=max(1, len(system + user) // 4),
            tokens_out=1,
            cost_usd=0.0,
            fallback_used=False,
            latency_ms=0.0,
            cache_hit=False,
        )

    def call_with_tools(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        schema: dict[str, Any],
        schema_name: str,
        max_tokens: int,
        temperature: float = 0.0,
        timeout: float | None = None,
    ) -> AgentTurnResult:
        """Scripted agent turn: ``tool_script`` is a FIFO of tool-call or final-answer turns."""
        self.calls += 1
        self.agent_calls += 1
        self.last_max_tokens[schema_name] = max_tokens
        self.last_timeouts[schema_name] = timeout
        self.last_tools = list(tools)
        if schema_name in self.raise_on:
            raise LLMUnavailableError(f"fake llm unavailable for {schema_name}")
        turn = self.tool_script.pop(0) if self.tool_script else None
        tokens_in = max(1, sum(len(str(m.get("content") or "")) for m in messages) // 4)
        if turn is not None and isinstance(turn, dict) and "tool_calls" in turn:
            calls = [
                ToolCallRequest(
                    id=str(call.get("id") or f"call_{index + 1}"),
                    name=str(call.get("name") or ""),
                    arguments=dict(call.get("arguments") or {}),
                )
                for index, call in enumerate(turn.get("tool_calls") or [])
            ]
            return AgentTurnResult(
                content=None,
                tool_calls=calls,
                model="fake-llm",
                tokens_in=tokens_in,
                tokens_out=1,
                cost_usd=0.0,
            )
        if turn is not None:
            content = turn.get("content") if isinstance(turn, dict) and "content" in turn else turn
        else:
            content = self._default_agent_payload(messages)
        return AgentTurnResult(
            content=deepcopy(content),
            tool_calls=[],
            model="fake-llm",
            tokens_in=tokens_in,
            tokens_out=1,
            cost_usd=0.0,
        )

    def _default_agent_payload(self, messages: list[dict[str, Any]]) -> dict[str, Any]:
        text = "\n".join(str(message.get("content") or "") for message in messages)
        chunk_ids = _CHUNK_ID_RE.findall(text)
        if not chunk_ids:
            return {
                "chosen_chunk_id": "",
                "steps": [],
                "summary": _SUMMARY,
                "missing_evidence": [],
            }
        first = chunk_ids[0]
        return {
            "chosen_chunk_id": first,
            "steps": [
                {
                    "step": 1,
                    "claim": _SUMMARY,
                    "evidence_chunk_ids": [first],
                    "rule_id": None,
                }
            ],
            "summary": _SUMMARY,
            "missing_evidence": [],
        }

    def _default_payload(self, schema_name: str, user: str) -> dict[str, Any]:
        if schema_name == "scope_gate":
            return {"in_scope": True, "reason_code": "product_classification"}
        if schema_name == "query_reformulation":
            query = _extract_query(user)
            tokens = [t for t in _TOKEN_RE.findall(fold_text(query)) if len(t) >= 4]
            return {
                "search_query": query,
                "variants": [],
                "extracted": {"product_terms": tokens[:8]},
                "confidence": 0.8,
            }
        if schema_name == "classification":
            chunk_ids = _CHUNK_ID_RE.findall(user)
            if not chunk_ids:
                return {
                    "chosen_chunk_id": "",
                    "steps": [],
                    "summary": _SUMMARY,
                    "missing_evidence": [],
                }
            first = chunk_ids[0]
            return {
                "chosen_chunk_id": first,
                "steps": [
                    {
                        "step": 1,
                        "claim": _SUMMARY,
                        "evidence_chunk_ids": [first],
                        "rule_id": None,
                    }
                ],
                "summary": _SUMMARY,
                "missing_evidence": [],
            }
        return {}


def _iso(moment: datetime) -> str:
    return moment.isoformat()


class FakeClassificationRepository:
    """In-memory conversations, messages, reviews, request log and traces."""

    def __init__(self, events: list[dict[str, Any]] | None = None) -> None:
        self._conversations: dict[str, dict[str, Any]] = {}
        self._order: int = 0
        self._requests: dict[str, dict[str, Any]] = {}
        self._trace_ids: set[str] = set()
        self._reviews: list[ReviewRecord] = []
        self.events: list[dict[str, Any]] = list(events or [])

    def create_conversation(self, created_at: datetime | None = None) -> ConversationCreated:
        moment = created_at or datetime.now(UTC)
        conversation_id = f"conv_{uuid4().hex[:16]}"
        name = moment.strftime("%d/%m/%Y %H:%M")
        self._order += 1
        self._conversations[conversation_id] = {
            "id": conversation_id,
            "created_at": moment,
            "name": name,
            "messages": [],
            "seq": self._order,
        }
        return ConversationCreated(id=conversation_id, created_at=_iso(moment), name=name)

    def list_conversations(self, days: int = 7) -> list[ConversationSummary]:
        cutoff = datetime.now(UTC) - timedelta(days=days)
        items = [
            item
            for item in self._conversations.values()
            if item["created_at"] >= cutoff
        ]
        items.sort(key=lambda item: (item["created_at"], item["seq"]), reverse=True)
        return [
            ConversationSummary(
                id=item["id"],
                name=item["name"],
                created_at=_iso(item["created_at"]),
                message_count=len(item["messages"]),
            )
            for item in items
        ]

    def get_conversation(self, conversation_id: str | None = None) -> ConversationDetail | None:
        if conversation_id is None:
            return None
        item = self._conversations.get(conversation_id)
        if item is None:
            return None
        return ConversationDetail(
            id=item["id"],
            created_at=_iso(item["created_at"]),
            name=item["name"],
            message_count=len(item["messages"]),
            messages=list(item["messages"]),
        )

    def add_exchange(
        self,
        conversation_id: str,
        query_text: str,
        answer: ClassificationResponse,
    ) -> tuple[ConversationMessage, ConversationMessage]:
        item = self._conversations.get(conversation_id)
        if item is None:
            raise NotFoundError(f"conversation not found: {conversation_id}")
        moment = datetime.now(UTC)
        now = _iso(moment)
        assistant_ts = _iso(moment + timedelta(microseconds=1))
        user_message = ConversationMessage(
            id=f"msg_{uuid4().hex[:16]}",
            role="user",
            created_at=now,
            query_text=query_text,
        )
        score = answer.confidence.score if answer.confidence is not None else None
        assistant_message = ConversationMessage(
            id=f"msg_{uuid4().hex[:16]}",
            role="assistant",
            created_at=assistant_ts,
            request_id=answer.request_id,
            classification_status=answer.status,
            confidence_score=round(score * 100) if score is not None else None,
            result_code=answer.result.code if answer.result is not None else None,
            result_description=answer.result.description if answer.result is not None else None,
            answer_json=answer.model_dump(mode="json"),
        )
        item["messages"].extend([user_message, assistant_message])
        return user_message, assistant_message

    def record_request(
        self,
        request_id: str,
        trace_id: str,
        status: str,
        *,
        query_text: str | None = None,
        result_code: str | None = None,
    ) -> None:
        entry = self._requests.get(request_id) or {}
        if query_text is None:
            query_text = entry.get("query_text")
        if result_code is None:
            result_code = entry.get("result_code")
        self._requests[request_id] = {
            "request_id": request_id,
            "trace_id": trace_id,
            "status": status,
            "query_text": query_text,
            "result_code": result_code,
        }
        self._trace_ids.add(trace_id)

    def get_request_log(self) -> list[dict[str, Any]]:
        return [dict(entry) for entry in self._requests.values()]

    def add_review(self, request_id: str, request: ReviewRequest) -> ReviewRecord:
        if request_id not in self._requests:
            raise NotFoundError(f"request not found: {request_id}")
        record = ReviewRecord(
            request_id=request_id,
            reviewer=request.reviewer,
            decision=request.decision,
            final_code=request.final_code,
            comment=request.comment,
            reviewed_at=_iso(datetime.now(UTC)),
        )
        self._reviews.append(record)
        return record

    def get_trace(self, trace_id: str) -> TraceResponse | None:
        if trace_id not in self._trace_ids:
            return None
        events = [
            TraceEventOut(stage=event["stage"], at=event.get("at"), data=event.get("data", {}))
            for event in self.events
            if event.get("trace_id") == trace_id
        ]
        return TraceResponse(trace_id=trace_id, events=events)
