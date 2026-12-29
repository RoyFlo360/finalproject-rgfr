"""Integration tests: migration 0002_corpus on SQLite (guarded) and Postgres.

The 0002 revision creates the corpus tables. Postgres-only DDL (the pgvector
extension, vector columns, generated tsvector column, HNSW/GIN indexes) must be
guarded so the whole migration chain still runs on SQLite in hermetic tests.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command
from tests.conftest import test_database_url

ROOT = Path(__file__).resolve().parents[2]
CORPUS_TABLES = (
    "dataset_snapshots",
    "documents",
    "chunks",
    "corpus_lexicon",
    "ingest_runs",
)


def _config(url: str) -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    config.attributes["configure_logger"] = False
    return config


def _sqlite_url(db_path: Path) -> str:
    return f"sqlite:///{db_path.as_posix()}"


def _head_revision(config: Config) -> str:
    """The current head revision, resolved from the migration script directory."""
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(config).get_current_head() or ""


# --- SQLite (hermetic) ------------------------------------------------------


def test_upgrade_head_on_sqlite_lands_on_0002_corpus(tmp_path: Path) -> None:
    db_path = tmp_path / "migration_0002.db"
    config = _config(_sqlite_url(db_path))

    command.upgrade(config, "head")

    engine = create_engine(_sqlite_url(db_path))
    try:
        assert "alembic_version" in inspect(engine).get_table_names()
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
        assert [row[0] for row in rows] == [_head_revision(config)]
    finally:
        engine.dispose()


def test_downgrade_base_on_sqlite_empties_alembic_version(tmp_path: Path) -> None:
    db_path = tmp_path / "migration_0002_down.db"
    config = _config(_sqlite_url(db_path))

    command.upgrade(config, "head")
    command.downgrade(config, "base")

    engine = create_engine(_sqlite_url(db_path))
    try:
        if "alembic_version" in inspect(engine).get_table_names():
            with engine.connect() as conn:
                rows = conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
            assert rows == []
    finally:
        engine.dispose()


def test_upgrade_then_downgrade_one_revision_on_sqlite(tmp_path: Path) -> None:
    db_path = tmp_path / "migration_0002_step.db"
    config = _config(_sqlite_url(db_path))

    command.upgrade(config, "head")
    command.downgrade(config, "0001_baseline")

    engine = create_engine(_sqlite_url(db_path))
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
        assert [row[0] for row in rows] == ["0001_baseline"]
    finally:
        engine.dispose()


# --- Postgres (opt-in) ------------------------------------------------------


@pytest.mark.postgres
def test_upgrade_head_on_postgres_creates_the_corpus_tables() -> None:
    url = test_database_url()
    assert url is not None, "the postgres marker should have skipped this test"
    config = _config(url)

    command.upgrade(config, "head")

    engine = create_engine(url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert set(CORPUS_TABLES) <= tables
        with engine.connect() as conn:
            version_rows = conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
        assert [row[0] for row in version_rows] == [_head_revision(config)]
    finally:
        engine.dispose()


@pytest.mark.postgres
def test_chunks_embedding_is_a_vector_column_on_postgres() -> None:
    url = test_database_url()
    assert url is not None, "the postgres marker should have skipped this test"
    command.upgrade(_config(url), "head")

    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT data_type, udt_name FROM information_schema.columns "
                    "WHERE table_name = 'chunks' AND column_name = 'embedding'"
                )
            ).fetchone()
    finally:
        engine.dispose()
    assert row is not None, "chunks.embedding is missing"
    assert row[0] == "USER-DEFINED" or row[1] == "vector", f"unexpected embedding column: {row}"
    assert row[1] == "vector"


@pytest.mark.postgres
def test_chunks_content_tsv_is_a_generated_column_on_postgres() -> None:
    url = test_database_url()
    assert url is not None, "the postgres marker should have skipped this test"
    command.upgrade(_config(url), "head")

    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT data_type, udt_name, is_generated, generation_expression "
                    "FROM information_schema.columns "
                    "WHERE table_name = 'chunks' AND column_name = 'content_tsv'"
                )
            ).fetchone()
    finally:
        engine.dispose()
    assert row is not None, "chunks.content_tsv is missing"
    assert row[2] == "ALWAYS", f"content_tsv must be a generated column: {row}"
    expression = (row[3] or "").lower()
    assert "to_tsvector" in expression
    assert "spanish" in expression


@pytest.mark.postgres
def test_pgvector_extension_is_installed_on_postgres() -> None:
    url = test_database_url()
    assert url is not None, "the postgres marker should have skipped this test"
    command.upgrade(_config(url), "head")

    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
            ).fetchone()
    finally:
        engine.dispose()
    assert row is not None, "the vector extension must be created by migration 0002"
