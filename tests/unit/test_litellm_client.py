"""Unit tests: LiteLLMClient fallback handling for reasoning models and truncation.

Hermetic: ``litellm.completion`` is replaced by a recorder; no provider is called.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from customs_rag.classification.llm_adapters import LiteLLMClient
from customs_rag.shared.exceptions import LLMUnavailableError
from tests.conftest import build_settings

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}}


def _response(content: str, *, finish_reason: str = "stop") -> SimpleNamespace:
    message = SimpleNamespace(content=content)
    choice = SimpleNamespace(message=message, finish_reason=finish_reason)
    usage = SimpleNamespace(prompt_tokens=100, completion_tokens=50)
    return SimpleNamespace(choices=[choice], usage=usage)


class _Recorder:
    """Fake litellm.completion: records kwargs, answers (or raises) by model."""

    def __init__(self, handlers: dict[str, Any]) -> None:
        self.handlers = handlers
        self.calls: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        handler = self.handlers[kwargs["model"]]
        if isinstance(handler, Exception):
            raise handler
        return handler


def _client(monkeypatch: pytest.MonkeyPatch, recorder: _Recorder) -> LiteLLMClient:
    import litellm

    monkeypatch.setattr(litellm, "completion", recorder)
    return LiteLLMClient(
        build_settings(
            LLM_PRIMARY_MODEL="deepseek/deepseek-flash",
            LLM_FALLBACK_MODEL="gpt-6-luna",
        )
    )


def _call(client: LiteLLMClient, max_tokens: int = 1024) -> Any:
    return client.call_structured(
        system="sistema",
        user="usuario",
        schema=SCHEMA,
        schema_name="query_reformulation",
        max_tokens=max_tokens,
    )


def test_primary_success_uses_strict_schema_and_temperature_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _Recorder({"deepseek/deepseek-flash": _response(json.dumps({"ok": True}))})
    result = _call(_client(monkeypatch, recorder))
    assert result.content == {"ok": True}
    assert result.model == "deepseek/deepseek-flash"
    assert result.fallback_used is False
    assert len(recorder.calls) == 1
    call = recorder.calls[0]
    assert call["response_format"]["json_schema"]["strict"] is True
    assert call["temperature"] == 0.0
    assert "reasoning_effort" not in call


def test_fallback_reasoning_model_disables_reasoning_and_non_strict_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _Recorder(
        {
            "deepseek/deepseek-flash": RuntimeError("provider down"),
            "gpt-6-luna": _response(json.dumps({"ok": True})),
        }
    )
    result = _call(_client(monkeypatch, recorder))
    assert result.model == "gpt-6-luna"
    assert result.fallback_used is True
    assert len(recorder.calls) == 2
    fallback = recorder.calls[1]
    # gpt-6-luna rejects temperature=0 while reasoning is active.
    assert fallback["reasoning_effort"] == "none"
    assert fallback["temperature"] == 0.0
    # Pydantic schemas omit additionalProperties: strict would be a BadRequest.
    assert fallback["response_format"]["json_schema"]["strict"] is False


def test_finish_reason_length_counts_as_a_failure_and_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _Recorder(
        {
            "deepseek/deepseek-flash": _response('{"ok": tr', finish_reason="length"),
            "gpt-6-luna": _response(json.dumps({"ok": True})),
        }
    )
    result = _call(_client(monkeypatch, recorder), max_tokens=512)
    assert result.model == "gpt-6-luna"
    assert result.fallback_used is True
    assert recorder.calls[0]["max_tokens"] == 512
    assert recorder.calls[1]["max_tokens"] == 512


def test_both_providers_failing_raises_llm_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _Recorder(
        {
            "deepseek/deepseek-flash": _response("{}", finish_reason="length"),
            "gpt-6-luna": RuntimeError("no answer"),
        }
    )
    with pytest.raises(LLMUnavailableError):
        _call(_client(monkeypatch, recorder))
    assert [c["model"] for c in recorder.calls] == ["deepseek/deepseek-flash", "gpt-6-luna"]


def _tool_response(
    tool_calls: list[SimpleNamespace] | None = None, content: str = ""
) -> SimpleNamespace:
    message = SimpleNamespace(content=content, tool_calls=tool_calls or [])
    choice = SimpleNamespace(message=message, finish_reason="tool_calls" if tool_calls else "stop")
    usage = SimpleNamespace(prompt_tokens=100, completion_tokens=50)
    return SimpleNamespace(choices=[choice], usage=usage)


def _agent_call(client: LiteLLMClient) -> Any:
    return client.call_with_tools(
        messages=[{"role": "user", "content": "hola"}],
        tools=[{"type": "function", "function": {"name": "get_rates", "parameters": {}}}],
        schema=SCHEMA,
        schema_name="classification_agent",
        max_tokens=3000,
    )


def test_call_with_tools_parses_tool_calls_and_sends_the_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    call = SimpleNamespace(
        id="call_1",
        function=SimpleNamespace(
            name="get_rates", arguments=json.dumps({"code": "04021001", "why": "lookup_rates"})
        ),
    )
    recorder = _Recorder({"deepseek/deepseek-flash": _tool_response([call])})
    result = _agent_call(_client(monkeypatch, recorder))
    assert result.content is None
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].id == "call_1"
    assert result.tool_calls[0].name == "get_rates"
    assert result.tool_calls[0].arguments == {"code": "04021001", "why": "lookup_rates"}
    recorded = recorder.calls[0]
    assert recorded["tools"][0]["function"]["name"] == "get_rates"
    assert recorded["tool_choice"] == "auto"
    assert "response_format" not in recorded
    assert result.cost_usd > 0


def test_call_with_tools_falls_back_to_the_final_answer_and_parses_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _Recorder(
        {
            "deepseek/deepseek-flash": RuntimeError("provider down"),
            "gpt-6-luna": _tool_response(content=json.dumps({"ok": True})),
        }
    )
    result = _agent_call(_client(monkeypatch, recorder))
    assert result.model == "gpt-6-luna"
    assert result.fallback_used is True
    assert result.content == {"ok": True}
    assert result.tool_calls == []
    assert recorder.calls[1]["reasoning_effort"] == "none"


def test_call_with_tools_raises_llm_unavailable_when_both_providers_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _Recorder(
        {
            "deepseek/deepseek-flash": RuntimeError("down"),
            "gpt-6-luna": RuntimeError("down"),
        }
    )
    with pytest.raises(LLMUnavailableError):
        _agent_call(_client(monkeypatch, recorder))
