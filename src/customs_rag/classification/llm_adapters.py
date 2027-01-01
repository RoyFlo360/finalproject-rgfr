"""LiteLLM adapter for structured-output calls (native json_schema response_format)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from customs_rag.classification.ports import AgentTurnResult, LLMResult, ToolCallRequest
from customs_rag.shared.exceptions import LLMUnavailableError

if TYPE_CHECKING:
    from customs_rag.shared.config import Settings


def _api_key_for(model: str, settings: Settings) -> str | None:
    if model.lower().startswith("deepseek/"):
        return settings.DEEPSEEK_API_KEY
    return settings.OPENAI_API_KEY


def _prices_for(model: str, settings: Settings) -> tuple[float, float]:
    name = model.lower()
    if "deepseek" in name:
        return settings.PRICE_DEEPSEEK_FLASH_IN, settings.PRICE_DEEPSEEK_FLASH_OUT
    if "gpt-6-luna" in name or "luna" in name:
        return settings.PRICE_GPT_6_LUNA_IN, settings.PRICE_GPT_6_LUNA_OUT
    return settings.PRICE_DEEPSEEK_FLASH_IN, settings.PRICE_DEEPSEEK_FLASH_OUT


def _usage(response: Any) -> tuple[int, int]:
    usage = getattr(response, "usage", None)
    if usage is None and isinstance(response, dict):
        usage = response.get("usage")
    if usage is None:
        return 0, 0
    if isinstance(usage, dict):
        tokens_in = int(usage.get("prompt_tokens") or 0)
        tokens_out = int(usage.get("completion_tokens") or 0)
        return tokens_in, tokens_out
    tokens_in = int(getattr(usage, "prompt_tokens", 0) or 0)
    tokens_out = int(getattr(usage, "completion_tokens", 0) or 0)
    return tokens_in, tokens_out


def _content_of(response: Any) -> str:
    if isinstance(response, dict):
        message = (response.get("choices") or [{}])[0].get("message") or {}
        return str(message.get("content") or "")
    message = response.choices[0].message
    return str(getattr(message, "content", "") or "")


def _is_openai_reasoning_model(model: str) -> bool:
    """Models that reject temperature=0 while reasoning is active (gpt-6-luna)."""
    name = model.lower()
    return "gpt-6-luna" in name or "luna" in name


def _finish_reason(response: Any) -> str | None:
    try:
        if isinstance(response, dict):
            return (response.get("choices") or [{}])[0].get("finish_reason")
        return getattr(response.choices[0], "finish_reason", None)
    except Exception:  # noqa: BLE001 - missing finish_reason is just "unknown"
        return None


def _response_format(schema_name: str, schema: dict[str, Any], *, strict: bool) -> dict[str, Any]:
    return {
        "type": "json_schema",
        "json_schema": {"name": schema_name, "schema": schema, "strict": strict},
    }


def _field(obj: Any, key: str) -> Any:
    """Read ``key`` from a dict or attribute object (LiteLLM returns either)."""
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)


def _message_of(response: Any) -> Any:
    if isinstance(response, dict):
        choices = response.get("choices") or [{}]
        return (choices[0] or {}).get("message") or {}
    return response.choices[0].message


def _tool_calls_of(message: Any) -> list[ToolCallRequest]:
    """Parse OpenAI-style tool calls from a response message (dict or object)."""
    raw = _field(message, "tool_calls") or []
    calls: list[ToolCallRequest] = []
    for index, item in enumerate(raw):
        function = _field(item, "function") or {}
        name = str(_field(function, "name") or "")
        arguments = _field(function, "arguments")
        if isinstance(arguments, str):
            try:
                parsed = json.loads(arguments or "{}")
            except ValueError:
                parsed = {}
        elif isinstance(arguments, dict):
            parsed = arguments
        else:
            parsed = {}
        calls.append(
            ToolCallRequest(
                id=str(_field(item, "id") or f"call_{index + 1}"),
                name=name,
                arguments=parsed if isinstance(parsed, dict) else {},
            )
        )
    return calls


class LiteLLMClient:
    """LLMClient backed by LiteLLM with one fallback model attempt. Never logs payloads."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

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
        import time

        import litellm  # lazy: never imported at module level

        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        resolved_timeout = timeout if timeout is not None else self.settings.LLM_TIMEOUT_SECONDS
        attempts = [
            (self.settings.LLM_PRIMARY_MODEL, False),
            (self.settings.LLM_FALLBACK_MODEL, True),
        ]
        last_error: Exception | None = None
        for model, is_fallback in attempts:
            started = time.perf_counter()
            reasoning_model = _is_openai_reasoning_model(model)
            kwargs: dict[str, Any] = {
                "model": model,
                "messages": messages,
                # Strict json_schema needs additionalProperties:false on every
                # object; Pydantic schemas omit it, so the OpenAI reasoning
                # fallback runs non-strict (strict would be a BadRequestError).
                "response_format": _response_format(schema_name, schema, strict=not reasoning_model),
                "temperature": temperature,
                "max_tokens": max_tokens,
                "timeout": resolved_timeout,
                "api_key": _api_key_for(model, self.settings),
            }
            if reasoning_model:
                # gpt-6-luna rejects temperature=0 while reasoning is active
                # (UnsupportedParamsError); turning reasoning off allows it.
                kwargs["reasoning_effort"] = "none"
            try:
                response = litellm.completion(**kwargs)
                if _finish_reason(response) == "length":
                    raise ValueError("structured response truncated (finish_reason=length)")
                content = json.loads(_content_of(response))
            except Exception as exc:  # noqa: BLE001 - any provider failure falls through
                last_error = exc
                continue
            tokens_in, tokens_out = _usage(response)
            price_in, price_out = _prices_for(model, self.settings)
            cost = round((tokens_in * price_in + tokens_out * price_out) / 1_000_000, 6)
            return LLMResult(
                content=content,
                model=model,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=cost,
                fallback_used=is_fallback,
                latency_ms=(time.perf_counter() - started) * 1000.0,
                cache_hit=False,
            )
        raise LLMUnavailableError(
            f"no LLM provider answered for {schema_name}: {type(last_error).__name__}"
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
        """One agent turn with OpenAI-style tools and the same fallback and pricing."""
        import time

        import litellm  # lazy: never imported at module level

        resolved_timeout = timeout if timeout is not None else self.settings.LLM_TIMEOUT_SECONDS
        attempts = [
            (self.settings.LLM_PRIMARY_MODEL, False),
            (self.settings.LLM_FALLBACK_MODEL, True),
        ]
        last_error: Exception | None = None
        for model, is_fallback in attempts:
            started = time.perf_counter()
            reasoning_model = _is_openai_reasoning_model(model)
            kwargs: dict[str, Any] = {
                "model": model,
                "messages": messages,
                "tools": tools,
                "tool_choice": "auto",
                "temperature": temperature,
                "max_tokens": max_tokens,
                "timeout": resolved_timeout,
                "api_key": _api_key_for(model, self.settings),
            }
            if reasoning_model:
                kwargs["reasoning_effort"] = "none"
            try:
                response = litellm.completion(**kwargs)
                if _finish_reason(response) == "length":
                    raise ValueError("agent turn truncated (finish_reason=length)")
                tool_calls = _tool_calls_of(_message_of(response))
                content = None if tool_calls else json.loads(_content_of(response) or "{}")
            except Exception as exc:  # noqa: BLE001 - any provider failure falls through
                last_error = exc
                continue
            tokens_in, tokens_out = _usage(response)
            price_in, price_out = _prices_for(model, self.settings)
            cost = round((tokens_in * price_in + tokens_out * price_out) / 1_000_000, 6)
            return AgentTurnResult(
                content=content,
                tool_calls=tool_calls,
                model=model,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=cost,
                fallback_used=is_fallback,
                latency_ms=(time.perf_counter() - started) * 1000.0,
            )
        raise LLMUnavailableError(
            f"no LLM provider answered for {schema_name}: {type(last_error).__name__}"
        )
