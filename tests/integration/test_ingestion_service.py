"""Integration tests: IngestionService with in-memory store and fake embedder.

The snapshot is injected through the extractor seam
(``customs_rag.corpus.adapters.extract_duckdb.read_snapshot``); the DuckDB file
on disk only needs to exist so its SHA-256 can be computed. No GIR archive is
present next to the fake file, so GIR extraction is skipped and the run still
completes with rows + notes + noms chunks.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

import customs_rag.corpus.adapters.extract_duckdb as extract_duckdb
from customs_rag.corpus.adapters.extract_duckdb import SnapshotData
from customs_rag.corpus.fakes import FakeEmbedder, InMemoryChunkStore
from customs_rag.corpus.service import IngestionService
from customs_rag.shared.exceptions import EmbedderError
from tests.conftest import build_settings

DATASET_VERSION = "2026.12.23.r0001"
BATCH_SIZE = 3
STAGES = [
    "extract",
    "clean",
    "normalize",
    "validate",
    "reconcile",
    "chunk",
    "embed",
    "index",
]
SOURCE_ID = "source-cb3d8f4d63f1f5fce8ac515ab6e985814c6756422bbae8621cd16f11c77b4197"
NOTE_ID = "7c6489edc7b104cdf5deb6fce679f1e98b43929a7522be7c5c0c75417fa44862"
NOM_ID = "4c3a5a8971c45651d8d32cc6788e8838b0977bbc1a9ff59a49d45d757b6d4f90"
GIR_SHA = "b" * 64


def _format(code: str) -> str:
    if len(code) == 2:
        return code
    if len(code) == 4:
        return f"{code[:2]}.{code[2:]}"
    if len(code) == 6:
        return f"{code[:4]}.{code[4:]}"
    if len(code) == 8:
        return f"{code[:4]}.{code[4:6]}.{code[6:]}"
    return f"{code[:4]}.{code[4:6]}.{code[6:8]} {code[8:]}"


def _row(code: str, level: str, description: str, **overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "record_id": f"rec_{code}",
        "record_hash": f"hash_{code}",
        "code": code,
        "formatted_code": _format(code),
        "level": level,
        "hs2": code[:2],
        "hs4": code[:4] if len(code) >= 4 else None,
        "hs6": code[:6] if len(code) >= 6 else None,
        "fraccion8": code[:8] if len(code) >= 8 else None,
        "nico2": code[8:] if len(code) == 10 else None,
        "nico10": code if len(code) == 10 else None,
        "name": description.rstrip("."),
        "description": description,
        "unit_code": None,
        "unit_name": None,
        "igi_text": None,
        "igi_kind": None,
        "igi_value": None,
        "ige_text": None,
        "ige_kind": None,
        "ige_value": None,
        "ligie_version": "LIGIE-2022",
        "dataset_version": DATASET_VERSION,
        "schema_version": "2",
        "validity_basis": "observed_snapshot",
        "rate_effective_from": None,
        "rate_effective_to": None,
        "effective_from": None,
        "effective_to": None,
        "primary_source_document_id": SOURCE_ID,
        "primary_source_authority": "Secretaría de Economía / SNICE",
        "primary_source_url": "https://www.snice.gob.mx/fracciones.xlsx",
    }
    row.update(overrides)
    return row


def _rows(variant: str = "default") -> list[dict[str, Any]]:
    if variant == "apple":
        return _apple_rows()
    fraccion_desc = (
        "Leche en polvo o en pastillas."
        if variant == "default"
        else "Leche en polvo o en pastillas, descremada."
    )
    return [
        _row("04", "hs2", "Leche y productos lácteos; huevos de ave; miel natural."),
        _row("0402", "hs4", "Leche y nata (crema), concentradas o con adición de azúcar."),
        _row("040210", "hs6", "En polvo, gránulos o demás formas sólidas."),
        _row(
            "04021001",
            "fraccion8",
            fraccion_desc,
            unit_name="Kg",
            igi_text="45",
            igi_kind="ad_valorem",
            igi_value=45.0,
            ige_text="Ex.",
            ige_kind="exento",
            ige_value=0.0,
        ),
        _row(
            "04021099",
            "fraccion8",
            "Las demás.",
            unit_name="Kg",
            igi_text="AMX (10%+0.36 Dls por Kg de azúcar)",
            igi_kind="compuesta",
            ige_text="Ex.",
            ige_kind="exento",
            ige_value=0.0,
        ),
        _row(
            "0402100101",
            "nico10",
            "Leche en polvo o en pastillas, descremada.",
            unit_name="Kg",
            igi_text="45",
            igi_kind="ad_valorem",
            igi_value=45.0,
            ige_text="Ex.",
            ige_kind="exento",
            ige_value=0.0,
        ),
    ]


def _apple_rows() -> list[dict[str, Any]]:
    """A second, disjoint hierarchy for append-mode runs (distinct chunk ids)."""
    return [
        _row("20", "hs2", "Preparaciones de hortalizas, frutas u otros frutos."),
        _row("2009", "hs4", "Jugos (zumos) de frutas u otros frutos."),
        _row("200971", "hs6", "Jugo de manzana, con un valor Brix inferior o igual a 20."),
        _row(
            "20097101",
            "fraccion8",
            "Jugo de manzana.",
            unit_name="L",
            igi_text="Ex.",
            igi_kind="exento",
            ige_text="Ex.",
            ige_kind="exento",
            ige_value=0.0,
        ),
    ]


def _notes() -> list[dict[str, Any]]:
    return [
        {
            "national_note_id": NOTE_ID,
            "chapter": "04",
            "scope_type": "chapter",
            "scope_value": "04",
            "applicability_basis": "explicit",
            "note_number": "1",
            "national_note_version_id": NOTE_ID,
            "text": "La leche en polvo descremada se clasifica en la fracción 0402.10.01.",
            "effective_from": None,
            "effective_to": None,
            "source_document_id": SOURCE_ID,
        }
    ]


def _noms() -> list[dict[str, Any]]:
    return [
        {
            "nom_requirement_id": NOM_ID,
            "fraction8": "04021001",
            "numeral": 1,
            "numeral_meaning": "import_noms",
            "section": None,
            "nom": "NOM-222-SCFI/SAGARPA-2018",
            "scope": "Únicamente: Leche en polvo o deshidratada descremada.",
            "nico_json": '[{"nico":"00","description":"Leche en polvo o en pastillas."}]',
            "annex_page": 481,
            "source_document_id": SOURCE_ID,
        }
    ]


def _sources() -> list[dict[str, Any]]:
    return [
        {
            "source_document_id": SOURCE_ID,
            "authority": "Secretaría de Economía / SNICE",
            "publication_venue": "SNICE",
            "title": "Fracciones arancelarias LIGIE 2022",
            "source_url": "https://www.snice.gob.mx/fracciones.xlsx",
            "media_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "sha256": "a" * 64,
            "local_path": "out/work/raw/fracciones.xlsx",
            "published_at": None,
            "effective_from": None,
            "effective_to": None,
            "observed_at": "2026-12-23",
            "retrieved_at": "2026-12-23T13:29:08",
        }
    ]


def _manifest() -> dict[str, Any]:
    return {
        "dataset_version": DATASET_VERSION,
        "schema_version": 2,
        "ligie_version": "LIGIE-2022",
        "effective_as_of": "2026-12-23",
        "row_count": 6,
    }


def _snapshot_data(variant: str = "default") -> SnapshotData:
    return SnapshotData(
        rows=_rows(variant),
        notes=_notes(),
        noms=_noms(),
        sources=_sources(),
        manifest=_manifest(),
    )


class FailingEmbedder(FakeEmbedder):
    """Fake embedder that fails on every call."""

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise EmbedderError("embedding provider down")


@pytest.fixture
def batch_size() -> int:
    return BATCH_SIZE


@pytest.fixture
def store() -> InMemoryChunkStore:
    return InMemoryChunkStore()


@pytest.fixture
def embedder() -> FakeEmbedder:
    return FakeEmbedder()


@pytest.fixture
def service(store: InMemoryChunkStore, embedder: FakeEmbedder) -> IngestionService:
    settings = build_settings(EMBEDDING_BATCH_SIZE=BATCH_SIZE)
    return IngestionService(store, embedder, settings=settings)


def _write_source(directory: Path, name: str, payload: bytes) -> Path:
    path = directory / name
    path.write_bytes(payload)
    return path


def _inject(monkeypatch: pytest.MonkeyPatch, variant: str = "default") -> SnapshotData:
    data = _snapshot_data(variant)
    monkeypatch.setattr(extract_duckdb, "read_snapshot", lambda path: data)
    return data


def _stored_items(collection: Any) -> list[Any]:
    if isinstance(collection, dict):
        return list(collection.values())
    return list(collection)


def _item_id(item: Any) -> str:
    if isinstance(item, dict):
        return str(item.get("id") or item.get("chunk_id") or item.get("document_id"))
    return str(getattr(item, "id", None))


def _chunk_ids(store: InMemoryChunkStore) -> set[str]:
    return {_item_id(item) for item in _stored_items(store.chunks)}


def _document_ids(store: InMemoryChunkStore) -> set[str]:
    return {_item_id(item) for item in _stored_items(store.documents)}


def _snapshots(store: InMemoryChunkStore) -> list[Any]:
    return _stored_items(store.snapshots)


def _snapshot_with_sha(store: InMemoryChunkStore, sha: str) -> Any:
    matches = [snap for snap in _snapshots(store) if getattr(snap, "sha256", None) == sha]
    assert len(matches) == 1, f"expected one snapshot with sha {sha[:12]}, got {len(matches)}"
    return matches[0]


# --- happy path -------------------------------------------------------------


def test_run_snapshot_completes_with_all_eight_stages_in_order(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    service: IngestionService,
) -> None:
    _inject(monkeypatch)
    source = _write_source(tmp_path, "fake.duckdb", b"fake-duckdb-payload")

    report = service.run_snapshot(source)

    assert report.status == "completed"
    assert [stage.stage for stage in report.stages] == STAGES
    assert all(stage.ok for stage in report.stages)
    assert report.error is None
    assert report.mode == "replace"
    assert report.rows == 6
    assert report.chunks == 8
    assert report.duration_ms >= 0
    assert report.dataset_version == DATASET_VERSION
    assert report.run_id


def test_chunks_persisted_equal_rows_plus_notes_plus_noms(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    store: InMemoryChunkStore,
    service: IngestionService,
) -> None:
    _inject(monkeypatch)
    source = _write_source(tmp_path, "fake.duckdb", b"fake-duckdb-payload")

    report = service.run_snapshot(source)

    ids = _chunk_ids(store)
    assert len(_stored_items(store.chunks)) == 6 + 1 + 1
    assert report.chunks == len(ids)
    assert "chunk_node_04021001" in ids
    assert "chunk_node_0402100101" in ids
    assert "chunk_note_04_1" in ids
    assert f"chunk_nom_{NOM_ID[:12]}" in ids
    assert "chunk_gir_1" not in ids
    assert "chunk_rc_1" not in ids


def test_documents_are_created_for_every_chunk_kind(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    store: InMemoryChunkStore,
    service: IngestionService,
) -> None:
    _inject(monkeypatch)
    source = _write_source(tmp_path, "fake.duckdb", b"fake-duckdb-payload")

    service.run_snapshot(source)

    documents = _document_ids(store)
    assert "doc_node_04021001" in documents
    assert "doc_note_04_1" in documents
    assert f"doc_nom_{NOM_ID[:12]}" in documents


def test_active_snapshot_is_set_after_a_run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    store: InMemoryChunkStore,
    service: IngestionService,
) -> None:
    _inject(monkeypatch)
    source = _write_source(tmp_path, "fake.duckdb", b"fake-duckdb-payload")

    report = service.run_snapshot(source)

    active = store.active_snapshot()
    assert active is not None
    assert active.state == "active"
    assert active.id == report.snapshot_id
    assert store.active_snapshot_id() == report.snapshot_id
    assert active.dataset_version == DATASET_VERSION
    assert active.chunks_count == 8
    assert active.rows_count == 6
    assert store.snapshot_by_sha(active.sha256) is not None
    assert store.active_snapshot_summary() is not None


def test_embedder_batches_respect_the_configured_batch_size(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    embedder: FakeEmbedder,
    service: IngestionService,
) -> None:
    _inject(monkeypatch)
    source = _write_source(tmp_path, "fake.duckdb", b"fake-duckdb-payload")

    service.run_snapshot(source)

    assert embedder.calls
    assert all(size <= BATCH_SIZE for size in embedder.calls)
    assert sum(embedder.calls) == 8
    assert embedder.texts_embedded == 8
    assert max(embedder.calls) == BATCH_SIZE


def test_lexicon_is_rebuilt_with_folded_product_tokens(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    store: InMemoryChunkStore,
    service: IngestionService,
) -> None:
    _inject(monkeypatch)
    source = _write_source(tmp_path, "fake.duckdb", b"fake-duckdb-payload")

    service.run_snapshot(source)

    lexicon = store.lexicon()
    assert lexicon, "the corpus lexicon must be rebuilt on snapshot swap"
    assert "leche" in lexicon
    assert "descremada" in lexicon
    assert all(token == token.lower() for token in lexicon)
    assert all(len(token) >= 4 for token in lexicon)
    assert "en" not in lexicon
    assert "las" not in lexicon


# --- idempotency ------------------------------------------------------------


def test_second_replace_run_with_the_same_sha_is_unchanged(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    store: InMemoryChunkStore,
    embedder: FakeEmbedder,
    service: IngestionService,
) -> None:
    data = _inject(monkeypatch)
    source = _write_source(tmp_path, "fake.duckdb", b"fake-duckdb-payload")
    first = service.run_snapshot(source)
    texts_before = embedder.texts_embedded
    calls_before = list(embedder.calls)
    chunks_before = len(_stored_items(store.chunks))

    monkeypatch.setattr(extract_duckdb, "read_snapshot", lambda path: data)
    second = service.run_snapshot(source)

    assert first.status == "completed"
    assert second.status == "unchanged"
    assert embedder.texts_embedded == texts_before
    assert embedder.calls == calls_before
    assert len(_stored_items(store.chunks)) == chunks_before
    assert store.active_snapshot_id() == first.snapshot_id


# --- replace semantics ------------------------------------------------------


def test_replace_swaps_the_active_snapshot_and_supersedes_the_previous(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    store: InMemoryChunkStore,
    embedder: FakeEmbedder,
    service: IngestionService,
) -> None:
    _inject(monkeypatch)
    first_source = _write_source(tmp_path, "first.duckdb", b"first-payload")
    first = service.run_snapshot(first_source)

    _inject(monkeypatch, variant="other")
    second_source = _write_source(tmp_path, "second.duckdb", b"second-payload")
    second = service.run_snapshot(second_source)

    assert second.status == "completed"
    assert second.snapshot_id != first.snapshot_id
    active = store.active_snapshot()
    assert active is not None
    assert active.id == second.snapshot_id
    previous = _snapshot_with_sha(store, _sha(first_source))
    assert previous.state == "superseded"
    assert active.chunks_count == 8
    assert embedder.texts_embedded == 16


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- failure handling -------------------------------------------------------


def test_embedder_failure_returns_failed_report_and_keeps_the_active_snapshot(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    store: InMemoryChunkStore,
) -> None:
    _inject(monkeypatch)
    ok_embedder = FakeEmbedder()
    settings = build_settings(EMBEDDING_BATCH_SIZE=BATCH_SIZE)
    ok_service = IngestionService(store, ok_embedder, settings=settings)
    first_source = _write_source(tmp_path, "first.duckdb", b"first-payload")
    first = ok_service.run_snapshot(first_source)
    assert first.status == "completed"
    active_before = store.active_snapshot_id()
    chunks_before = _chunk_ids(store)

    _inject(monkeypatch, variant="other")
    failing_service = IngestionService(store, FailingEmbedder(), settings=settings)
    failing_source = _write_source(tmp_path, "second.duckdb", b"second-payload")
    report = failing_service.run_snapshot(failing_source)

    assert report.status == "failed"
    assert report.error
    assert store.active_snapshot_id() == active_before
    assert store.active_snapshot() is not None
    assert store.active_snapshot().id == first.snapshot_id
    failed = _snapshot_with_sha(store, _sha(failing_source))
    assert failed.state == "failed"
    assert _chunk_ids(store) == chunks_before


def test_failed_run_records_the_failing_stage(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    store: InMemoryChunkStore,
) -> None:
    _inject(monkeypatch)
    settings = build_settings(EMBEDDING_BATCH_SIZE=BATCH_SIZE)
    service = IngestionService(store, FailingEmbedder(), settings=settings)
    source = _write_source(tmp_path, "fake.duckdb", b"fake-duckdb-payload")

    report = service.run_snapshot(source)

    assert report.status == "failed"
    stage_by_name = {stage.stage: stage for stage in report.stages}
    assert "embed" in stage_by_name
    assert stage_by_name["embed"].ok is False
    assert store.active_snapshot() is None


# --- append mode ------------------------------------------------------------


def test_append_mode_adds_documents_and_chunks_without_removing_existing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    store: InMemoryChunkStore,
    embedder: FakeEmbedder,
    service: IngestionService,
) -> None:
    _inject(monkeypatch)
    first_source = _write_source(tmp_path, "first.duckdb", b"first-payload")
    first = service.run_snapshot(first_source)
    chunk_ids_before = _chunk_ids(store)
    document_ids_before = _document_ids(store)
    chunks_before = len(_stored_items(store.chunks))
    documents_before = len(_stored_items(store.documents))

    _inject(monkeypatch, variant="apple")
    second_source = _write_source(tmp_path, "second.duckdb", b"second-payload")
    report = service.run_snapshot(second_source, mode="append")

    assert first.status == "completed"
    assert report.status == "completed"
    assert report.mode == "append"
    chunk_ids_after = _chunk_ids(store)
    assert chunk_ids_before <= chunk_ids_after
    assert "chunk_node_20097101" in chunk_ids_after
    assert len(_stored_items(store.chunks)) > chunks_before
    assert document_ids_before <= _document_ids(store)
    assert "doc_node_20097101" in _document_ids(store)
    assert len(_stored_items(store.documents)) > documents_before
    assert embedder.texts_embedded > 8
