"""SQLAlchemy declarative base and lazy engine/session helpers.

Importing this module creates nothing: no engine, no connection, no SQLite file.
The engine is built on first use by the dependency factories.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """Portable declarative base. Postgres-only types (Vector, JSONB) get RagBase."""


def _prepare_sqlite_path(url: str) -> None:
    """Create the parent directory of a SQLite file URL, if it has one."""
    try:
        parsed = make_url(url)
    except Exception:  # noqa: BLE001 - a malformed URL fails later, loudly
        return
    if not parsed.drivername.startswith("sqlite"):
        return
    database = parsed.database
    if not database or database == ":memory:":
        return
    Path(database).expanduser().parent.mkdir(parents=True, exist_ok=True)


def build_engine(url: str) -> Engine:
    """Build a synchronous SQLAlchemy engine for ``url``."""
    _prepare_sqlite_path(url)
    kwargs: dict = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    return create_engine(url, **kwargs)


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


def is_postgres_url(url: str) -> bool:
    """True when ``url`` targets Postgres (the pgvector store is Postgres-only)."""
    try:
        return make_url(url).get_backend_name() == "postgresql"
    except Exception:  # noqa: BLE001 - malformed URL
        return False
