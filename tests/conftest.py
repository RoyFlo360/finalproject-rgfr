"""Shared fixtures. Hermetic: no network, no real database, no real Redis.

Every test builds the app through ``create_app(settings)`` and overrides the
dependency factories with fakes. Settings are constructed with ``_env_file=None``
and explicit values so a developer's ``.env`` cannot change the result.

Opt-in markers are skipped automatically when their prerequisite is absent:

- ``postgres``: needs ``TEST_DATABASE_URL`` pointing at Postgres+pgvector.
- ``real_data``: needs the arancel-mx snapshot (``SNAPSHOT_PATH`` or default).
- ``live_llm``: needs ``RAG_LIVE_LLM=1`` and a real provider key.
- ``ui``: needs ``PLAYWRIGHT_UI=1`` and a running server.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from customs_rag.api.main import create_app
from customs_rag.shared.config import REPO_ROOT, Settings, get_settings
from customs_rag.shared.dependencies import get_database_probe, get_redis_probe

DEFAULT_SNAPSHOT_DIR = (REPO_ROOT / ".." / "arancel-mx" / "data").resolve()


def build_settings(**overrides: Any) -> Settings:
    """Hermetic Settings: defaults from code, never from ``.env`` or the shell."""
    values: dict[str, Any] = {
        "APP_ENV": "development",
        "CORS_ALLOWED_ORIGINS": "http://localhost:8501",
        "OPENAI_API_KEY": "sk-test-dummy",
        "DEEPSEEK_API_KEY": "sk-test-dummy",
        "LLM_FAKE": True,
        # Hermetic: a test must never write into the repo evals/logs_agent_trace/.
        "AGENT_TRACE_LOG_ENABLED": False,
        # Hermetic: never configure Logfire export unless a test explicitly asks.
        "LOGFIRE_TOKEN": None,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def snapshot_dir() -> Path | None:
    """The arancel-mx data directory when present on disk."""
    configured = os.environ.get("SNAPSHOT_PATH")
    candidate = Path(configured) if configured else DEFAULT_SNAPSHOT_DIR
    if not candidate.is_absolute():
        candidate = (REPO_ROOT / candidate).resolve()
    return candidate if (candidate / "arancel_mx.duckdb").is_file() else None


def test_database_url() -> str | None:
    """The opt-in Postgres URL for ``@postgres`` tests, if configured."""
    url = os.environ.get("TEST_DATABASE_URL")
    return url or None


async def probe_ok() -> tuple[bool, str]:
    return True, "ok"


async def probe_db_down() -> tuple[bool, str]:
    return False, "OperationalError"


async def probe_redis_down() -> tuple[bool, str]:
    return False, "ConnectionError"


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Strip settings-related environment variables for every test."""
    for key in list(os.environ):
        if key.startswith(("CORS_", "DATABASE_", "REDIS_", "APP_", "LOG_LEVEL", "AGENT_TRACE_",
                           "LOGFIRE_", "CACHE_", "RERANK_")):
            monkeypatch.delenv(key, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def settings() -> Settings:
    return build_settings()


@pytest.fixture
def app(settings: Settings):
    application = create_app(settings)
    application.dependency_overrides[get_settings] = lambda: settings
    application.dependency_overrides[get_database_probe] = lambda: probe_ok
    application.dependency_overrides[get_redis_probe] = lambda: probe_ok
    yield application
    application.dependency_overrides.clear()


@pytest.fixture
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip opt-in markers when their prerequisite is absent."""
    skip_postgres = pytest.mark.skip(reason="needs TEST_DATABASE_URL (Postgres+pgvector)")
    skip_real = pytest.mark.skip(reason="needs the arancel-mx snapshot on disk")
    skip_live = pytest.mark.skip(reason="needs RAG_LIVE_LLM=1 and a provider key")
    skip_ui = pytest.mark.skip(reason="needs PLAYWRIGHT_UI=1 and a running server")

    has_pg = test_database_url() is not None
    has_snapshot = snapshot_dir() is not None
    has_live = os.environ.get("RAG_LIVE_LLM") == "1"
    has_ui = os.environ.get("PLAYWRIGHT_UI") == "1"

    for item in items:
        own = item.get_closest_marker
        if own("postgres") and not has_pg:
            item.add_marker(skip_postgres)
        if own("real_data") and not has_snapshot:
            item.add_marker(skip_real)
        if own("live_llm") and not has_live:
            item.add_marker(skip_live)
        if own("ui") and not has_ui:
            item.add_marker(skip_ui)
