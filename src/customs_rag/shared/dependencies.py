"""Composition root: lazy, lru_cached factories for shared collaborators.

Every shared singleton (Settings, engine, session factory, Redis client, probe
callables) is built here and nowhere else. Tests replace them through
``app.dependency_overrides`` or by calling ``cache_clear`` on the factory.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from customs_rag.shared.config import Settings, get_settings
from customs_rag.shared.database import build_engine, build_session_factory

Probe = Callable[[], tuple[bool, str]]

_LOCK = threading.RLock()
_ENGINES: dict[str, Engine] = {}


def get_engine() -> Engine:
    """The shared SQLAlchemy engine for ``Settings.DATABASE_URL`` (built on first use)."""
    settings = get_settings()
    url = settings.DATABASE_URL
    with _LOCK:
        engine = _ENGINES.get(url)
        if engine is None:
            engine = build_engine(url)
            _ENGINES[url] = engine
        return engine


def get_session_factory() -> sessionmaker[Session]:
    """A session factory bound to the shared engine."""
    return build_session_factory(get_engine())


def reset_engines() -> None:
    """Dispose and forget cached engines (tests and settings changes)."""
    with _LOCK:
        for engine in _ENGINES.values():
            engine.dispose()
        _ENGINES.clear()


async def _probe_database() -> tuple[bool, str]:
    """``SELECT 1`` with the probe timeout. Returns (ok, short detail)."""
    timeout = get_settings().PROBE_TIMEOUT_SECONDS

    def _run() -> None:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))

    try:
        await asyncio.wait_for(asyncio.to_thread(_run), timeout=timeout)
        return True, "ok"
    except Exception as exc:  # noqa: BLE001 - any failure means not ready
        return False, type(exc).__name__


async def _probe_redis() -> tuple[bool, str]:
    """``PING`` with the probe timeout. Returns (ok, short detail)."""
    client = None
    settings = get_settings()
    timeout = settings.PROBE_TIMEOUT_SECONDS
    try:
        from redis import asyncio as aioredis

        client = aioredis.from_url(
            settings.REDIS_URL,
            socket_connect_timeout=timeout,
            socket_timeout=timeout,
        )
        await asyncio.wait_for(client.ping(), timeout=timeout)
        return True, "ok"
    except Exception as exc:  # noqa: BLE001 - any failure means not ready
        return False, type(exc).__name__
    finally:
        if client is not None:
            try:
                await client.aclose()
            except Exception:  # noqa: BLE001 - closing a dead client is not a failure
                pass


def get_database_probe() -> Probe:
    """Readiness probe for Postgres/SQLite. Overridden in tests with a fake."""
    return _probe_database


def get_redis_probe() -> Probe:
    """Readiness probe for Redis. Overridden in tests with a fake."""
    return _probe_redis


__all__ = [
    "Probe",
    "Settings",
    "get_database_probe",
    "get_engine",
    "get_redis_probe",
    "get_session_factory",
    "get_settings",
    "reset_engines",
]
