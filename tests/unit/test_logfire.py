"""Unit tests: guarded Logfire export, redaction and the trace-sink wrapper (spec 017)."""

from __future__ import annotations

import sys
import types
from typing import Any

import pytest
from structlog.testing import capture_logs

from customs_rag.api.main import create_app
from customs_rag.observability import logfire as lf
from customs_rag.observability.logfire import (
    LogfireTraceSink,
    configure_logfire,
    logfire_configured,
    logfire_message,
    redact_fields,
    reset_logfire_state,
    wrap_with_logfire,
)
from customs_rag.observability.trace_sink import FakeTraceSink, NoopTraceSink
from tests.conftest import build_settings


class _FakeLogfire(types.ModuleType):
    def __init__(self, *, fail: bool = False) -> None:
        super().__init__("logfire")
        self.fail = fail
        self.configured: list[dict[str, Any]] = []
        self.fastapi_apps: list[Any] = []
        self.httpx_calls = 0
        self.info_calls: list[tuple[str, dict[str, Any]]] = []

    def configure(self, **kwargs: Any) -> None:
        if self.fail:
            raise RuntimeError("logfire down")
        self.configured.append(kwargs)

    def instrument_fastapi(self, app: Any) -> None:
        self.fastapi_apps.append(app)

    def instrument_httpx(self) -> None:
        self.httpx_calls += 1

    def info(self, message: str, **kwargs: Any) -> None:
        self.info_calls.append((message, kwargs))


@pytest.fixture(autouse=True)
def _reset():
    reset_logfire_state()
    yield
    reset_logfire_state()


def _install(monkeypatch: pytest.MonkeyPatch, fake: _FakeLogfire) -> None:
    monkeypatch.setitem(sys.modules, "logfire", fake)


def test_no_token_never_imports_or_configures(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeLogfire()
    _install(monkeypatch, fake)
    settings = build_settings(LOGFIRE_ENABLED=True, LOGFIRE_TOKEN=None)
    assert configure_logfire(settings) is False
    assert fake.configured == []
    assert logfire_configured() is False


def test_disabled_flag_is_a_noop_even_with_a_token(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeLogfire()
    _install(monkeypatch, fake)
    settings = build_settings(LOGFIRE_ENABLED=False, LOGFIRE_TOKEN="test-token")
    assert configure_logfire(settings) is False
    assert fake.configured == []


def test_token_configures_instruments_and_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeLogfire()
    _install(monkeypatch, fake)
    settings = build_settings(
        LOGFIRE_ENABLED=True, LOGFIRE_TOKEN="test-token", LOGFIRE_SERVICE_NAME="paca-test"
    )
    app = object()
    assert configure_logfire(settings, app=app) is True
    assert configure_logfire(settings, app=app) is True  # idempotent
    assert len(fake.configured) == 1
    call = fake.configured[0]
    assert call["service_name"] == "paca-test"
    assert call["token"] == "test-token"
    assert call["send_to_logfire"] == "if-token-present"
    assert call["console"] is False
    assert fake.fastapi_apps == [app]
    assert fake.httpx_calls == 1


def test_configure_failure_is_swallowed_and_logged(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, _FakeLogfire(fail=True))
    settings = build_settings(LOGFIRE_ENABLED=True, LOGFIRE_TOKEN="test-token")
    with capture_logs() as logs:
        assert configure_logfire(settings) is False
    assert any(entry.get("event") == "logfire_configure_failed" for entry in logs)


def test_redact_fields_drops_never_logged_keys_and_caps_values() -> None:
    redacted = redact_fields(
        {
            "query": "leche en polvo",
            "query_text": "leche",
            "text": "chunk text",
            "system": "s",
            "user": "u",
            "prompt": "p",
            "payload": {},
            "response": "r",
            "headers": {},
            "api_key": "sk-secret",
            "stage_ok": True,
            "candidates": 8,
            "detail": "x" * 900,
            "nested": {"query": "secret", "n": 1},
        }
    )
    for key in ("query", "query_text", "text", "system", "user", "prompt", "payload",
                "response", "headers", "api_key"):
        assert key not in redacted
    assert redacted["candidates"] == 8 and redacted["stage_ok"] is True
    assert len(redacted["detail"]) <= 400 and redacted["detail"].endswith("…")
    assert isinstance(redacted["nested"], str) and len(redacted["nested"]) <= 400


def test_trace_sink_forwards_downstream_and_emits_redacted(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeLogfire()
    _install(monkeypatch, fake)
    settings = build_settings(LOGFIRE_ENABLED=True, LOGFIRE_TOKEN="test-token")
    configure_logfire(settings)
    downstream = FakeTraceSink([])
    sink = LogfireTraceSink(downstream)
    sink.record("tr_1", "req_1", "retrieve", {"candidates": 3, "query": "leche en polvo"})
    assert downstream.events == [
        {"trace_id": "tr_1", "request_id": "req_1", "stage": "retrieve",
         "data": {"candidates": 3, "query": "leche en polvo"}}
    ]
    assert fake.info_calls == [("trace_retrieve", {"candidates": 3})]
    assert "leche" not in str(fake.info_calls)


def test_logfire_message_is_silent_until_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeLogfire()
    _install(monkeypatch, fake)
    logfire_message("retrieve", {"candidates": 2})
    assert fake.info_calls == []


def test_wrap_with_logfire_only_when_enabled_with_token() -> None:
    sink = NoopTraceSink()
    assert wrap_with_logfire(sink, build_settings(LOGFIRE_ENABLED=False, LOGFIRE_TOKEN="t")) is sink
    assert wrap_with_logfire(sink, build_settings(LOGFIRE_ENABLED=True, LOGFIRE_TOKEN=None)) is sink
    assert wrap_with_logfire(sink, build_settings(LOGFIRE_ENABLED=True, LOGFIRE_TOKEN="  ")) is sink
    wrapped = wrap_with_logfire(sink, build_settings(LOGFIRE_ENABLED=True, LOGFIRE_TOKEN="t"))
    assert isinstance(wrapped, LogfireTraceSink) and wrapped.downstream is sink


def test_create_app_without_token_does_not_configure(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeLogfire()
    _install(monkeypatch, fake)
    create_app(build_settings(LOGFIRE_ENABLED=True, LOGFIRE_TOKEN=None))
    assert fake.configured == []


def test_create_app_with_token_configures_once(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeLogfire()
    _install(monkeypatch, fake)
    settings = build_settings(LOGFIRE_ENABLED=True, LOGFIRE_TOKEN="test-token")
    create_app(settings)
    create_app(settings)
    assert len(fake.configured) == 1
    assert len(fake.fastapi_apps) == 1
    assert lf._STATE["configured"] is True
