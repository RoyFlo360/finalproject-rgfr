"""Postgres store regression tests (opt-in with TEST_DATABASE_URL).

The real ingestion run surfaced a bug the in-memory fake could not: the
IngestionService writes a placeholder snapshot row and then re-creates the same
id at index time. ``InMemoryChunkStore.create_snapshot`` upserts by dict key;
``PostgresChunkStore.create_snapshot`` must upsert too, or every real ingestion
fails at the index stage with a UniqueViolation.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from customs_rag.corpus.adapters.store_postgres import PostgresChunkStore
from customs_rag.corpus.schemas import SnapshotInfo
from tests.conftest import test_database_url


@pytest.fixture
def store() -> PostgresChunkStore:
    url = test_database_url()
    assert url is not None, "the postgres marker should have skipped this test"
    engine = create_engine(url)
    yield PostgresChunkStore(engine)
    engine.dispose()


@pytest.mark.postgres
def test_create_snapshot_twice_with_same_id_upserts_instead_of_raising(
    store: PostgresChunkStore,
) -> None:
    snapshot_id = "snap_upsert_probe"
    with store.engine.begin() as conn:
        conn.execute(
            text("DELETE FROM dataset_snapshots WHERE id = :id"), {"id": snapshot_id}
        )
    placeholder = SnapshotInfo(id=snapshot_id, sha256="a" * 64, state="failed")
    store.create_snapshot(placeholder)
    final = SnapshotInfo(
        id=snapshot_id,
        dataset_version="2026.12.23.r0001",
        schema_version="2",
        effective_as_of="2026-12-23",
        sha256="a" * 64,
        state="failed",
        rows_count=3,
        chunks_count=5,
        manifest={"notes": 1, "nom": 2, "gir": 16},
    )
    store.create_snapshot(final)
    with store.engine.begin() as conn:
        row = conn.execute(
            text(
                "SELECT dataset_version, rows_count, chunks_count, manifest->>'notes' "
                "FROM dataset_snapshots WHERE id = :id"
            ),
            {"id": snapshot_id},
        ).first()
        conn.execute(text("DELETE FROM dataset_snapshots WHERE id = :id"), {"id": snapshot_id})
    assert row is not None
    assert row[0] == "2026.12.23.r0001"
    assert (row[1], row[2]) == (3, 5)
    assert row[3] == "1"
