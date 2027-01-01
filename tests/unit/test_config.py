"""Unit tests: Settings defaults, env handling, CORS allow-list validation."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from customs_rag.shared.config import ENV_FILE, REPO_ROOT, Settings


def test_defaults_run_on_a_laptop() -> None:
    settings = Settings(_env_file=None)
    assert settings.APP_ENV == "development"
    assert settings.DATABASE_URL.startswith("sqlite:///")
    assert settings.REDIS_URL.startswith("redis://")
    assert settings.PROBE_TIMEOUT_SECONDS == 2.0
    assert settings.OPENAI_API_KEY is None
    assert settings.DEEPSEEK_API_KEY is None


def test_env_file_points_at_repo_root() -> None:
    assert ENV_FILE == REPO_ROOT / ".env"


def test_default_cors_origin_is_the_web_service() -> None:
    settings = Settings(_env_file=None)
    assert settings.cors_origins == ["http://localhost:8501"]


def test_cors_origins_are_parsed_and_trimmed() -> None:
    settings = Settings(
        _env_file=None,
        CORS_ALLOWED_ORIGINS=" http://localhost:8501 , http://127.0.0.1:8501 ",
    )
    assert settings.cors_origins == ["http://localhost:8501", "http://127.0.0.1:8501"]


def test_cors_wildcard_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, CORS_ALLOWED_ORIGINS="*")


def test_cors_wildcard_inside_a_list_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, CORS_ALLOWED_ORIGINS="http://localhost:8501,*")


def test_probe_timeout_boundaries() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, PROBE_TIMEOUT_SECONDS=0)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, PROBE_TIMEOUT_SECONDS=-1)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, PROBE_TIMEOUT_SECONDS=31)
    assert Settings(_env_file=None, PROBE_TIMEOUT_SECONDS=30).PROBE_TIMEOUT_SECONDS == 30


def test_llm_output_cap_default_is_3000() -> None:
    settings = Settings(_env_file=None)
    assert settings.LLM_MAX_OUTPUT_TOKENS == 3000


def test_scope_gate_classifier_budget_defaults() -> None:
    settings = Settings(_env_file=None)
    assert settings.SCOPE_GATE_MAX_TOKENS == 256
    assert settings.SCOPE_GATE_TIMEOUT_SECONDS == 10.0


def test_scope_gate_classifier_budget_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, SCOPE_GATE_MAX_TOKENS=0)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, SCOPE_GATE_TIMEOUT_SECONDS=0)


def test_rerank_is_enabled_by_default() -> None:
    assert Settings(_env_file=None).RERANK_ENABLED is True


def test_logfire_export_defaults_are_off_without_a_token() -> None:
    settings = Settings(_env_file=None)
    assert settings.LOGFIRE_ENABLED is True
    assert settings.LOGFIRE_TOKEN is None
    assert settings.LOGFIRE_SERVICE_NAME == "paca"


def test_cache_defaults_include_log_only_false() -> None:
    settings = Settings(_env_file=None)
    assert settings.CACHE_ENABLED is True
    assert settings.CACHE_LOG_ONLY is False
    assert settings.SEMANTIC_CACHE_THRESHOLD == 0.92


def test_env_var_overrides_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    settings = Settings(_env_file=None)
    assert settings.APP_ENV == "production"


def test_unknown_env_value_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, APP_ENV="not-an-env")
