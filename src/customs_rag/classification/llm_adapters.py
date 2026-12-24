"""LiteLLM adapter for structured-output calls (native json_schema response_format)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from customs_rag.classification.ports import LLMResult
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
        response_format = {
            "type": "json_schema",
            "json_schema": {"name": schema_name, "schema": schema, "strict": True},
        }
        resolved_timeout = timeout if timeout is not None else self.settings.LLM_TIMEOUT_SECONDS
        attempts = [
            (self.settings.LLM_PRIMARY_MODEL, False),
            (self.settings.LLM_FALLBACK_MODEL, True),
        ]
        last_error: Exception | None = None
        for model, is_fallback in attempts:
            started = time.perf_counter()
            try:
                response = litellm.completion(
                    model=model,
                    messages=messages,
                    response_format=response_format,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    timeout=resolved_timeout,
                    api_key=_api_key_for(model, self.settings),
                )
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
