"""Unit tests: deterministic chunk text and metadata for every corpus chunk kind."""

from __future__ import annotations

import re
from typing import Any

from customs_rag.corpus.chunking import (
    build_gir_chunks,
    build_node_chunks,
    build_nom_chunks,
    build_note_chunks,
    build_upload_chunks,
    chunk_hash,
    chunk_node_text,
    token_count,
)
from customs_rag.corpus.gir_parser import GirRule

from customs_rag.corpus.schemas import REQUIRED_CHUNK_METADATA_KEYS, ChunkDraft

SNAPSHOT_ID = "snap_test_0001"
DATASET_VERSION = "2026.12.23.r0001"
SOURCE_ID = "source-cb3d8f4d63f1f5fce8ac515ab6e985814c6756422bbae8621cd16f11c77b4197"
SOURCE_URL = "https://www.snice.gob.mx/~oracle/SNICE_DOCS/FRACCIONESARANCELARIAS-LIGIE.xlsx"
SOURCE_SHA = "a" * 64
SOURCE_TITLE = "Fracciones arancelarias LIGIE 2022"
SOURCE_AUTHORITY = "Secretaría de Economía / SNICE"

HS2_DESC = (
    "Leche y productos lácteos; huevos de ave; miel natural; productos comestibles de "
    "origen animal, no expresados ni comprendidos en otra parte"
)
HS4_DESC = "Leche y nata (crema), concentradas o con adición de azúcar u otro edulcorante."
HS6_DESC = (
    "En polvo, gránulos o demás formas sólidas, con un contenido de materias grasas "
    "inferior o igual al 1.5% en peso."
)
FRACCION_DESC = "Leche en polvo o en pastillas."
FRACCION_OTROS_DESC = "Las demás."
NICO_DESC = "Leche en polvo o en pastillas, descremada."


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


def _row(
    code: str,
    level: str,
    description: str,
    *,
    unit_name: str | None = None,
    igi_text: str | None = None,
    igi_kind: str | None = None,
    igi_value: float | None = None,
    ige_text: str | None = None,
    ige_kind: str | None = None,
    ige_value: float | None = None,
) -> dict[str, Any]:
    return {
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
        "unit_name": unit_name,
        "igi_text": igi_text,
        "igi_kind": igi_kind,
        "igi_value": igi_value,
        "ige_text": ige_text,
        "ige_kind": ige_kind,
        "ige_value": ige_value,
        "ligie_version": "LIGIE-2022",
        "dataset_version": DATASET_VERSION,
        "validity_basis": "observed_snapshot",
        "rate_effective_from": None,
        "rate_effective_to": None,
        "effective_from": None,
        "effective_to": None,
        "primary_source_document_id": SOURCE_ID,
        "primary_source_authority": SOURCE_AUTHORITY,
        "primary_source_url": SOURCE_URL,
        "source_document_id": SOURCE_ID,
        "source_authority": SOURCE_AUTHORITY,
        "source_url": SOURCE_URL,
        "source_sha256": SOURCE_SHA,
        "source_title": SOURCE_TITLE,
    }


HS2_ROW = _row("04", "hs2", HS2_DESC)
HS4_ROW = _row("0402", "hs4", HS4_DESC)
HS6_ROW = _row("040210", "hs6", HS6_DESC)
FRACCION_ROW = _row(
    "04021001",
    "fraccion8",
    FRACCION_DESC,
    unit_name="Kg",
    igi_text="45",
    igi_kind="ad_valorem",
    igi_value=45.0,
    ige_text="Ex.",
    ige_kind="exento",
    ige_value=0.0,
)
FRACCION_OTROS_ROW = _row(
    "04021099",
    "fraccion8",
    FRACCION_OTROS_DESC,
    unit_name="Kg",
    igi_text="AMX (10%+0.36 Dls por Kg de azúcar)",
    igi_kind="compuesta",
    ige_text="Ex.",
    ige_kind="exento",
    ige_value=0.0,
)
NICO_ROW = _row(
    "0402100101",
    "nico10",
    NICO_DESC,
    unit_name="Kg",
    igi_text="45",
    igi_kind="ad_valorem",
    igi_value=45.0,
    ige_text="Ex.",
    ige_kind="exento",
    ige_value=0.0,
)
ROWS: list[dict[str, Any]] = [HS2_ROW, HS4_ROW, HS6_ROW, FRACCION_ROW, FRACCION_OTROS_ROW, NICO_ROW]
NODE_IDS = [f"chunk_node_{row['code']}" for row in ROWS]

NOTE = {
    "national_note_id": "7c6489edc7b104cdf5deb6fce679f1e98b43929a7522be7c5c0c75417fa44862",
    "chapter": "04",
    "scope_type": "chapter",
    "scope_value": "04",
    "applicability_basis": "explicit",
    "note_number": "1",
    "national_note_version_id": "61cc4460db456f919ba744784fe1b820a99ce9242596dc16609ab319ae5d1d94",
    "text": "La leche en polvo descremada se clasifica en la fracción 0402.10.01.",
    "effective_from": None,
    "effective_to": None,
    "source_document_id": SOURCE_ID,
}
NOM = {
    "nom_requirement_id": "4c3a5a8971c45651d8d32cc6788e8838b0977bbc1a9ff59a49d45d757b6d4f90",
    "fraction8": "04021001",
    "numeral": 1,
    "numeral_meaning": "import_noms",
    "section": None,
    "nom": "NOM-222-SCFI/SAGARPA-2018",
    "scope": "Únicamente: Leche en polvo o deshidratada descremada.",
    "nico_json": '[{"nico":"00","description":"Leche en polvo o en pastillas."}]',
    "annex_page": 481,
    "source_document_id": "source-63d4fda861781ea1db0c883003aaba74e5b260c63d7183465a4ac1c063c552d9",
}
NOM_ID = "chunk_nom_4c3a5a8971c4"
NOM_DOC_ID = "doc_nom_4c3a5a8971c4"
GIR_SHA = "b" * 64
GIR_RULES = [
    GirRule(
        kind="gir",
        number=number,
        text=f"Texto de la regla general {number}.",
        page=848,
        label=f"Regla General Interpretativa {number}",
    )
    for number in range(1, 7)
] + [
    GirRule(
        kind="rc",
        number=number,
        text=f"Texto de la regla complementaria {number}.",
        page=850,
        label=f"Regla Complementaria {number}ª",
    )
    for number in range(1, 11)
]


def _by_id(chunks: list[ChunkDraft], chunk_id: str) -> ChunkDraft:
    matches = [chunk for chunk in chunks if chunk.id == chunk_id]
    assert len(matches) == 1, f"expected one chunk {chunk_id}, got {len(matches)}"
    return matches[0]


def _assert_required_metadata(chunk: ChunkDraft, snapshot_id: str = SNAPSHOT_ID) -> None:
    missing = [key for key in REQUIRED_CHUNK_METADATA_KEYS if key not in chunk.metadata]
    assert not missing, f"{chunk.id} missing metadata keys: {missing}"
    assert chunk.metadata["chunk_id"] == chunk.id
    assert chunk.metadata["document_id"] == chunk.document_id
    assert chunk.metadata["chunk_hash"] == chunk.chunk_hash
    assert chunk.metadata["snapshot_id"] == snapshot_id


# --- tariff nodes -----------------------------------------------------------


def test_build_node_chunks_returns_one_chunk_per_row() -> None:
    chunks = build_node_chunks(ROWS, SNAPSHOT_ID)
    assert len(chunks) == len(ROWS)
    assert {chunk.id for chunk in chunks} == set(NODE_IDS)


def test_node_chunk_ids_and_document_ids() -> None:
    chunks = build_node_chunks(ROWS, SNAPSHOT_ID)
    for chunk in chunks:
        code = chunk.id.removeprefix("chunk_node_")
        assert chunk.id == f"chunk_node_{code}"
        assert chunk.document_id == f"doc_node_{code}"


def test_every_node_metadata_contains_all_required_keys() -> None:
    for chunk in build_node_chunks(ROWS, SNAPSHOT_ID):
        _assert_required_metadata(chunk)
        assert chunk.metadata["kind"] == "tariff_node"
        assert chunk.metadata["strategy"] == "hierarchical_structural"
        assert chunk.metadata["dataset_version"] == DATASET_VERSION


def test_fraccion8_text_has_ordered_hierarchy_lines() -> None:
    chunk = _by_id(build_node_chunks(ROWS, SNAPSHOT_ID), "chunk_node_04021001")
    lines = chunk.text.splitlines()
    prefixes = ["Capítulo 04:", "Partida 04.02:", "Subpartida 0402.10:", "Fracción 0402.10.01:"]
    positions = []
    for prefix in prefixes:
        matches = [index for index, line in enumerate(lines) if line.startswith(prefix)]
        assert matches, f"missing line starting with {prefix!r} in {lines}"
        positions.append(matches[0])
    assert positions == sorted(positions)


def test_fraccion8_text_keeps_the_description_verbatim_and_the_unit() -> None:
    chunk = _by_id(build_node_chunks(ROWS, SNAPSHOT_ID), "chunk_node_04021001")
    lines = chunk.text.splitlines()
    assert f"Fracción 0402.10.01: {FRACCION_DESC}" in lines
    assert f"Capítulo 04: {HS2_DESC}" in lines
    assert f"Partida 04.02: {HS4_DESC}" in lines
    assert f"Subpartida 0402.10: {HS6_DESC}" in lines
    assert "Unidad: Kg" in lines
    assert chunk.metadata["description"] == FRACCION_DESC


def test_node_text_never_contains_rates() -> None:
    for chunk in build_node_chunks(ROWS, SNAPSHOT_ID):
        assert "45" not in chunk.text, f"rate leaked into text of {chunk.id}"
        assert "Ex." not in chunk.text, f"rate leaked into text of {chunk.id}"
        assert "ad_valorem" not in chunk.text
        assert "AMX" not in chunk.text


def test_fraccion8_rates_live_in_metadata_only() -> None:
    chunk = _by_id(build_node_chunks(ROWS, SNAPSHOT_ID), "chunk_node_04021001")
    metadata = chunk.metadata
    assert metadata["igi_text"] == "45"
    assert metadata["igi_kind"] == "ad_valorem"
    assert metadata["igi_value"] == 45.0
    assert metadata["ige_text"] == "Ex."
    assert metadata["ige_kind"] == "exento"
    assert metadata["ige_value"] == 0.0
    assert metadata["unit_name"] == "Kg"
    assert metadata["code"] == "04021001"
    assert metadata["formatted_code"] == "0402.10.01"
    assert metadata["level"] == "fraccion8"


def test_composite_rate_keeps_metadata_text_and_null_value() -> None:
    chunk = _by_id(build_node_chunks(ROWS, SNAPSHOT_ID), "chunk_node_04021099")
    assert chunk.metadata["igi_kind"] == "compuesta"
    assert chunk.metadata["igi_value"] is None
    assert chunk.metadata["igi_text"] == "AMX (10%+0.36 Dls por Kg de azúcar)"
    assert "AMX" not in chunk.text


def test_nico10_text_includes_the_fraccion8_line() -> None:
    chunk = _by_id(build_node_chunks(ROWS, SNAPSHOT_ID), "chunk_node_0402100101")
    lines = chunk.text.splitlines()
    assert f"Fracción 0402.10.01: {FRACCION_DESC}" in lines
    nico_lines = [line for line in lines if line.startswith("NICO")]
    assert nico_lines, f"missing NICO line in {lines}"
    assert NICO_DESC in nico_lines[0]
    assert chunk.metadata["level"] == "nico10"
    assert chunk.metadata["formatted_code"] == "0402.10.01 01"


def test_parent_path_metadata_lists_ancestors() -> None:
    chunks = build_node_chunks(ROWS, SNAPSHOT_ID)
    fraccion = _by_id(chunks, "chunk_node_04021001")
    assert fraccion.metadata["parent_path"] == [
        {"level": "hs2", "code": "04", "description": HS2_DESC},
        {"level": "hs4", "code": "0402", "description": HS4_DESC},
        {"level": "hs6", "code": "040210", "description": HS6_DESC},
    ]
    nico = _by_id(chunks, "chunk_node_0402100101")
    assert [entry["code"] for entry in nico.metadata["parent_path"]] == [
        "04",
        "0402",
        "040210",
        "04021001",
    ]
    assert [entry["level"] for entry in nico.metadata["parent_path"]] == [
        "hs2",
        "hs4",
        "hs6",
        "fraccion8",
    ]
    hs2 = _by_id(chunks, "chunk_node_04")
    assert hs2.metadata["parent_path"] == []


def test_node_chunk_hash_is_deterministic() -> None:
    first = {chunk.id: chunk for chunk in build_node_chunks(ROWS, SNAPSHOT_ID)}
    second = {chunk.id: chunk for chunk in build_node_chunks(ROWS, SNAPSHOT_ID)}
    assert set(first) == set(second)
    for chunk_id, chunk in first.items():
        assert chunk.chunk_hash == second[chunk_id].chunk_hash
        assert chunk.chunk_hash == chunk_hash(chunk.text)
        assert re.fullmatch(r"[0-9a-f]{64}", chunk.chunk_hash)


def test_node_token_counts_are_positive_and_match_the_text() -> None:
    for chunk in build_node_chunks(ROWS, SNAPSHOT_ID):
        assert chunk.token_count > 0
        assert chunk.token_count == token_count(chunk.text)


def test_chunk_node_text_helper_is_pure() -> None:
    text = chunk_node_text(FRACCION_ROW, [HS2_ROW, HS4_ROW, HS6_ROW])
    assert "Capítulo 04: " in text
    assert "Fracción 0402.10.01: Leche en polvo o en pastillas." in text
    assert "Unidad: Kg" in text
    assert "45" not in text
    assert "Ex." not in text


# --- national notes ---------------------------------------------------------


def test_build_note_chunks_id_text_and_metadata() -> None:
    chunks = build_note_chunks([NOTE], SNAPSHOT_ID)
    assert len(chunks) == 1
    chunk = chunks[0]
    assert chunk.id == "chunk_note_04_1"
    assert chunk.document_id == "doc_note_04_1"
    assert chunk.text.startswith("Nota nacional")
    assert "Capítulo 04" in chunk.text
    assert "nota 1" in chunk.text
    assert NOTE["text"] in chunk.text
    _assert_required_metadata(chunk)
    assert chunk.metadata["kind"] == "national_note"
    assert chunk.metadata["strategy"] == "hierarchical_structural"
    assert chunk.token_count > 0


# --- NOM requirements -------------------------------------------------------


def test_build_nom_chunks_id_text_and_metadata() -> None:
    chunks = build_nom_chunks([NOM], SNAPSHOT_ID)
    assert len(chunks) == 1
    chunk = chunks[0]
    assert chunk.id == NOM_ID
    assert chunk.document_id == NOM_DOC_ID
    assert chunk.text.startswith("Requisito NOM para la fracción 0402.10.01")
    assert "NOM-222-SCFI/SAGARPA-2018" in chunk.text
    assert "(numeral 1, import_noms)" in chunk.text
    assert "Únicamente: Leche en polvo o deshidratada descremada." in chunk.text
    assert "481" in chunk.text
    _assert_required_metadata(chunk)
    assert chunk.metadata["kind"] == "nom_requirement"
    assert chunk.metadata["strategy"] == "hierarchical_structural"
    assert chunk.token_count > 0


# --- GIR / complementary rules ---------------------------------------------


def test_build_gir_chunks_ids_and_text_prefixes() -> None:
    chunks = build_gir_chunks(GIR_RULES, SNAPSHOT_ID, GIR_SHA)
    assert len(chunks) == 16
    ids = {chunk.id for chunk in chunks}
    assert ids == {f"chunk_gir_{n}" for n in range(1, 7)} | {f"chunk_rc_{n}" for n in range(1, 11)}
    for number in range(1, 7):
        chunk = _by_id(chunks, f"chunk_gir_{number}")
        assert chunk.text.startswith(f"Regla General Interpretativa {number}")
        assert f"Texto de la regla general {number}." in chunk.text
    for number in range(1, 11):
        chunk = _by_id(chunks, f"chunk_rc_{number}")
        assert chunk.text.startswith(f"Regla Complementaria {number}ª")
        assert f"Texto de la regla complementaria {number}." in chunk.text


def test_build_gir_chunks_metadata_and_shared_document() -> None:
    for chunk in build_gir_chunks(GIR_RULES, SNAPSHOT_ID, GIR_SHA):
        assert chunk.document_id == "doc_gir"
        assert chunk.metadata["kind"] == "gir_rule"
        assert chunk.metadata["strategy"] == "hierarchical_structural"
        assert chunk.metadata["source_sha256"] == GIR_SHA
        assert chunk.token_count > 0
        _assert_required_metadata(chunk)
    documents = {chunk.document_id for chunk in build_gir_chunks(GIR_RULES, SNAPSHOT_ID, GIR_SHA)}
    assert documents == {"doc_gir"}


# --- uploaded documents -----------------------------------------------------


def test_build_upload_chunks_ids_and_metadata() -> None:
    sha = "c" * 64
    text = "Notas internas sobre leche en polvo descremada.\n\n" * 30
    chunks = build_upload_chunks("notas.txt", text, sha, SNAPSHOT_ID)
    assert chunks
    assert len({chunk.id for chunk in chunks}) == len(chunks)
    for chunk in chunks:
        assert chunk.id.startswith(f"chunk_doc_{sha[:12]}_")
        assert re.fullmatch(rf"chunk_doc_{sha[:12]}_\d+", chunk.id)
        assert chunk.document_id == f"doc_upload_{sha[:12]}"
        assert chunk.metadata["kind"] == "uploaded_doc"
        assert chunk.metadata["strategy"] == "recursive"
        assert chunk.token_count > 0
        assert chunk.chunk_hash == chunk_hash(chunk.text)
        _assert_required_metadata(chunk)
    joined = " ".join(chunk.text for chunk in chunks)
    assert "leche en polvo" in joined


def test_build_upload_chunks_document_id_follows_the_sha() -> None:
    sha_one = "1" * 64
    sha_two = "2" * 64
    first = build_upload_chunks("a.txt", "Contenido de prueba uno.", sha_one, SNAPSHOT_ID)
    second = build_upload_chunks("b.txt", "Contenido de prueba dos.", sha_two, SNAPSHOT_ID)
    assert {chunk.document_id for chunk in first} == {f"doc_upload_{sha_one[:12]}"}
    assert {chunk.document_id for chunk in second} == {f"doc_upload_{sha_two[:12]}"}


# --- pure helpers -----------------------------------------------------------


def test_chunk_hash_is_deterministic_sha256() -> None:
    first = chunk_hash("Leche en polvo o en pastillas.")
    second = chunk_hash("Leche en polvo o en pastillas.")
    other = chunk_hash("Leche y nata (crema), concentradas.")
    assert first == second
    assert first != other
    assert re.fullmatch(r"[0-9a-f]{64}", first)


def test_token_count_counts_cl100k_tokens() -> None:
    assert token_count("Leche en polvo o en pastillas.") == 10
    long_text = "Leche en polvo o en pastillas. " * 20
    assert token_count(long_text) > token_count("Leche en polvo")


def test_note_chunk_has_no_rates() -> None:
    for chunk in build_note_chunks([NOTE], SNAPSHOT_ID):
        assert "45" not in chunk.text
        assert "Ex." not in chunk.text
