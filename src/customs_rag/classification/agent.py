"""Bounded classification agent loop with read-only tools (spec 023).

The loop is hard-bounded: ``AGENT_MAX_STEPS`` model turns, ``AGENT_MAX_TOOL_CALLS``
tool executions, ``AGENT_TIMEOUT_SECONDS`` wall clock and ``AGENT_MAX_COST_USD``
cumulative spend per request. Any bound, provider failure or invalid output sets
a ``stop_reason`` and returns no answer; the caller falls back to the
deterministic pipeline. Every tool call is recorded as a ``tool:<name>`` trace
event and the loop once as an ``agent`` trace event.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from time import perf_counter
from typing import TYPE_CHECKING, Any

from customs_rag.classification.ports import TraceSink
from customs_rag.classification.schemas import GroundedAnswer, GroundedStep, MissingEvidence
from customs_rag.retrieval.ports import ScoredChunk
from customs_rag.shared.prompt_loader import render

if TYPE_CHECKING:
    from customs_rag.shared.config import Settings

__all__ = ["AGENT_PROMPT_VERSION", "AgentOutcome", "ClassificationAgent"]

AGENT_PROMPT_VERSION = "agent-v2"
_PROMPT_VERSION_DIR = "v2"
_SCHEMA_NAME = "classification_agent"


def _coerce_grounded_answer(content: Any) -> GroundedAnswer | None:
    """Build a GroundedAnswer from tolerant model JSON (spec 024).

    The model may omit ``step`` or send ``missing_evidence`` as strings; both
    are normalized instead of discarding an otherwise usable answer.
    """
    if not isinstance(content, dict):
        return None
    chosen = content.get("chosen_chunk_id")
    if not isinstance(chosen, str) or not chosen.strip():
        return None
    steps: list[GroundedStep] = []
    raw_steps = content.get("steps")
    if isinstance(raw_steps, list):
        for index, item in enumerate(raw_steps, start=1):
            if not isinstance(item, dict):
                continue
            claim = str(item.get("claim") or "").strip()
            ids = item.get("evidence_chunk_ids") or item.get("evidence_ids") or []
            if isinstance(ids, str):
                ids = [ids]
            evidence_ids = [str(value) for value in ids if value is not None and str(value)]
            if not claim or not evidence_ids:
                continue
            try:
                step_number = int(item.get("step") or index)
            except (TypeError, ValueError):
                step_number = index
            rule_id = item.get("rule_id")
            steps.append(
                GroundedStep(
                    step=step_number,
                    claim=claim,
                    evidence_chunk_ids=evidence_ids,
                    rule_id=str(rule_id) if rule_id else None,
                )
            )
    missing: list[MissingEvidence] = []
    raw_missing = content.get("missing_evidence") or []
    if isinstance(raw_missing, (str, dict)):
        raw_missing = [raw_missing]
    if isinstance(raw_missing, list):
        for item in raw_missing:
            if isinstance(item, str) and item.strip():
                missing.append(MissingEvidence(kind="missing_evidence", detail=item.strip()))
            elif isinstance(item, dict):
                detail = str(item.get("detail") or item.get("description") or "").strip()
                if not detail:
                    continue
                missing.append(
                    MissingEvidence(
                        kind=str(item.get("kind") or "missing_evidence"),
                        detail=detail,
                        needed_to_decide=bool(item.get("needed_to_decide", True)),
                    )
                )
    summary = str(content.get("summary") or "").strip()
    if not summary and steps:
        summary = steps[0].claim
    if not summary and not missing:
        return None
    return GroundedAnswer(
        summary=summary or "Sugerencia basada en la evidencia recuperada.",
        steps=steps,
        chosen_chunk_id=chosen.strip(),
        missing_evidence=missing,
    )


@dataclass
class AgentOutcome:
    """Result of one agent loop run: a grounded answer or a stop reason."""

    answer: GroundedAnswer | None
    stop_reason: str
    steps: int = 0
    tool_calls: int = 0
    tools: list[str] = field(default_factory=list)
    evidence: list[ScoredChunk] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    model: str | None = None
    fallback_used: bool = False
    latency_ms: float = 0.0


class ClassificationAgent:
    """Bounded tool loop over the ``ToolCapableLLMClient`` port."""

    def __init__(
        self,
        llm: Any,
        tools: Any,
        settings: Settings,
        *,
        trace_sink: TraceSink | None = None,
    ) -> None:
        self.llm = llm
        self.tools = tools
        self.settings = settings
        self.trace_sink = trace_sink

    def _trace(self, trace_id: str, request_id: str, stage: str, data: dict[str, Any]) -> None:
        if self.trace_sink is not None:
            self.trace_sink.record(trace_id, request_id, stage, data)

    def run(
        self,
        *,
        query: str,
        search_query: str,
        chunks: list[ScoredChunk],
        request_id: str,
        trace_id: str,
    ) -> AgentOutcome:
        """Run the bounded loop and return an outcome; never raises."""
        settings = self.settings
        started = perf_counter()
        deadline = started + settings.AGENT_TIMEOUT_SECONDS
        context = [
            {
                "chunk_id": chunk.chunk_id,
                "kind": (chunk.metadata or {}).get("kind") or "chunk",
                "level": (chunk.metadata or {}).get("level"),
                "code": (chunk.metadata or {}).get("code"),
                "text": chunk.text,
            }
            for chunk in chunks
        ]
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": render("agent", _PROMPT_VERSION_DIR, "system")},
            {
                "role": "user",
                "content": render(
                    "agent",
                    _PROMPT_VERSION_DIR,
                    "user",
                    query=query,
                    search_query=search_query,
                    chunks=context,
                ),
            },
        ]
        tool_schemas = self.tools.schemas()
        schema = GroundedAnswer.model_json_schema()

        steps = 0
        tool_calls = 0
        tools_used: list[str] = []
        tool_evidence: list[ScoredChunk] = []
        tokens_in = 0
        tokens_out = 0
        cost_usd = 0.0
        model: str | None = None
        fallback_used = False
        stop_reason = "max_steps"
        limit: Any = settings.AGENT_MAX_STEPS
        answer: GroundedAnswer | None = None

        while steps < settings.AGENT_MAX_STEPS:
            remaining = deadline - perf_counter()
            if remaining <= 0:
                stop_reason = "timeout"
                limit = settings.AGENT_TIMEOUT_SECONDS
                break
            steps += 1
            try:
                turn = self.llm.call_with_tools(
                    messages=messages,
                    tools=tool_schemas,
                    schema=schema,
                    schema_name=_SCHEMA_NAME,
                    max_tokens=settings.AGENT_STEP_MAX_TOKENS,
                    temperature=0.0,
                    timeout=min(settings.LLM_TIMEOUT_SECONDS, remaining),
                )
            except Exception:  # noqa: BLE001 - any provider failure falls back to deterministic
                stop_reason = "llm_unavailable"
                limit = None
                break
            tokens_in += turn.tokens_in
            tokens_out += turn.tokens_out
            cost_usd += turn.cost_usd
            model = turn.model or model
            fallback_used = fallback_used or turn.fallback_used
            if cost_usd > settings.AGENT_MAX_COST_USD:
                stop_reason = "cost_cap"
                limit = settings.AGENT_MAX_COST_USD
                break
            if turn.tool_calls:
                messages.append(
                    {
                        "role": "assistant",
                        "content": (
                            json.dumps(turn.content, ensure_ascii=False) if turn.content else ""
                        ),
                        "tool_calls": [
                            {
                                "id": call.id,
                                "type": "function",
                                "function": {
                                    "name": call.name,
                                    "arguments": json.dumps(
                                        call.arguments, ensure_ascii=False, default=str
                                    ),
                                },
                            }
                            for call in turn.tool_calls
                        ],
                    }
                )
                capped = False
                for call in turn.tool_calls:
                    if tool_calls >= settings.AGENT_MAX_TOOL_CALLS:
                        stop_reason = "max_tool_calls"
                        limit = settings.AGENT_MAX_TOOL_CALLS
                        capped = True
                        break
                    tool_calls += 1
                    outcome = self.tools.execute(call.name, call.arguments)
                    tools_used.append(outcome.name)
                    if outcome.evidence:
                        tool_evidence.extend(outcome.evidence)
                    self._trace(
                        trace_id,
                        request_id,
                        f"tool:{outcome.name}",
                        {
                            "why": outcome.why,
                            "results": outcome.results,
                            "latency_ms": round(outcome.latency_ms, 2),
                            "status": outcome.status,
                            "args": outcome.args,
                            "arg_hash": outcome.arg_hash,
                        },
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.id,
                            "name": outcome.name,
                            "content": outcome.message,
                        }
                    )
                if capped:
                    break
                if perf_counter() >= deadline:
                    stop_reason = "timeout"
                    limit = settings.AGENT_TIMEOUT_SECONDS
                    break
                continue
            answer = _coerce_grounded_answer(turn.content)
            if answer is not None:
                stop_reason = "completed"
                limit = None
                break
            if steps < settings.AGENT_MAX_STEPS and perf_counter() < deadline:
                messages.append(
                    {
                        "role": "assistant",
                        "content": json.dumps(turn.content or {}, ensure_ascii=False),
                    }
                )
                messages.append(
                    {"role": "user", "content": render("agent", _PROMPT_VERSION_DIR, "repair")}
                )
                continue
            stop_reason = "invalid_output"
            limit = None
            break
        else:
            stop_reason = "max_steps"
            limit = settings.AGENT_MAX_STEPS

        latency_ms = (perf_counter() - started) * 1000.0
        summary: dict[str, Any] = {
            "steps": steps,
            "tool_calls": tool_calls,
            "tools": tools_used,
            "stop_reason": stop_reason,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "cost_usd": round(cost_usd, 6),
            "prompt_version": AGENT_PROMPT_VERSION,
        }
        if stop_reason != "completed" and limit is not None:
            summary["limit"] = limit
        self._trace(trace_id, request_id, "agent", summary)

        return AgentOutcome(
            answer=answer if stop_reason == "completed" else None,
            stop_reason=stop_reason,
            steps=steps,
            tool_calls=tool_calls,
            tools=tools_used,
            evidence=tool_evidence,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            model=model,
            fallback_used=fallback_used,
            latency_ms=latency_ms,
        )
