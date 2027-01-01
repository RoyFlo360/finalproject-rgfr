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


@pytest.mark.postgres
def test_replace_chunks_moves_deterministic_document_ids_to_the_new_snapshot(
    store: PostgresChunkStore,
) -> None:
    """A new dataset version re-uses ``doc_node_<code>``; it must own its documents.

    With ``ON CONFLICT DO NOTHING`` the second snapshot kept zero documents
    (retrieval returned nothing). After the fix the incoming ids are deleted
    and re-inserted bound to the new snapshot.
    """
    from customs_rag.corpus.schemas import ChunkDraft, DocumentDraft

    old_id, new_id = "snap_owner_old", "snap_owner_new"
    doc = DocumentDraft(id="doc_node_04021001", kind="tariff_node", title="Fracción 0402.10.01")
    chunk = ChunkDraft(
        id="chunk_node_04021001",
        document_id="doc_node_04021001",
        text="Fracción 0402.10.01: Leche en polvo o en pastillas.",
        token_count=8,
        metadata={"kind": "tariff_node", "code": "04021001", "snapshot_id": old_id},
        chunk_hash="h1",
    )
    with store.engine.begin() as conn:
        for sid in (old_id, new_id):
            conn.execute(
                text("DELETE FROM documents WHERE snapshot_id = :id"), {"id": sid}
            )
            conn.execute(text("DELETE FROM dataset_snapshots WHERE id = :id"), {"id": sid})
    store.create_snapshot(SnapshotInfo(id=old_id, sha256="1" * 64, state="failed"))
    store.replace_chunks(old_id, [doc], [chunk])
    store.create_snapshot(SnapshotInfo(id=new_id, sha256="2" * 64, state="failed"))
    store.replace_chunks(
        new_id, [doc], [chunk.model_copy(update={"metadata": {**chunk.metadata, "snapshot_id": new_id}})]
    )
    try:
        with store.engine.begin() as conn:
            owner = conn.execute(
                text("SELECT snapshot_id FROM documents WHERE id = 'doc_node_04021001'")
            ).scalar()
        assert owner == new_id
        assert store.snapshot_counts(new_id)["chunks"] == 1
    finally:
        with store.engine.begin() as conn:
            for sid in (old_id, new_id):
                conn.execute(
                    text("DELETE FROM documents WHERE snapshot_id = :id"), {"id": sid}
                )
                conn.execute(text("DELETE FROM dataset_snapshots WHERE id = :id"), {"id": sid})
