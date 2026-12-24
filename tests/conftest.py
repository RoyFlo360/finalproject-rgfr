"""Shared fixtures. Hermetic: no network, no real database, no real Redis.

Every test builds the app through ``create_app(settings)`` and overrides the
probe dependencies with fakes. Settings are constructed with ``_env_file=None``
and explicit values so a developer's ``.env`` cannot change the result.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from customs_rag.api.main import create_app
from customs_rag.shared.config import Settings, get_settings
from customs_rag.shared.dependencies import get_database_probe, get_redis_probe


def build_settings(**overrides: Any) -> Settings:
    """Hermetic Settings: defaults from code, never from ``.env`` or the shell."""
    values: dict[str, Any] = {
        "APP_ENV": "development",
        "CORS_ALLOWED_ORIGINS": "http://localhost:8501",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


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
        if key.startswith(("CORS_", "DATABASE_", "REDIS_", "APP_", "LOG_LEVEL")):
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
