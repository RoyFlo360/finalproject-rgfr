"""Classification ports (LLM client, trace sink) and their result type."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class LLMResult:
    content: dict[str, Any]
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    fallback_used: bool = False
    latency_ms: float = 0.0
    cache_hit: bool = False


class LLMClient(Protocol):
    """Structured-output LLM port (native response_format json_schema)."""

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
    ) -> LLMResult: ...


@dataclass
class ToolCallRequest:
    """One tool call requested by the model in an agent turn."""

    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentTurnResult:
    """One model turn of the agent loop: either a final answer or tool calls."""

    content: dict[str, Any] | None
    tool_calls: list[ToolCallRequest]
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    fallback_used: bool = False
    latency_ms: float = 0.0


class ToolCapableLLMClient(Protocol):
    """LLM port for the bounded agent loop (OpenAI-style tools on a message history)."""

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
    ) -> AgentTurnResult: ...


class TraceSink(Protocol):
    """Persists per-request stage events."""

    def record(self, trace_id: str, request_id: str, stage: str, data: dict[str, Any]) -> None: ...


@dataclass
class GateDecision:
    in_scope: bool
    reason_code: str
    via: str = "deterministic"  # deterministic | classifier | degraded | disabled
    llm_calls: int = 0
    cached: bool = False
    extra: dict[str, Any] = field(default_factory=dict)
