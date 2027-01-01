"""Unit tests: code formatting, level detection, row validation, chunk cleaning.

The public names tested here (``normalize_code``, ``format_code``, ``code_level``,
``validate_rows``, ``clean_chunks``, ``CleanReport``) come from
``customs_rag.corpus.normalization``. Only ``normalize_code``/``format_code`` are
mirrored from the reference project; the rest are the minimal API chosen by the
QA worker where the build contract names no helper.
"""

from __future__ import annotations

from typing import Any

import pytest

from customs_rag.corpus.chunking import chunk_hash
from customs_rag.corpus.normalization import (
    CleanReport,
    clean_chunks,
    code_level,
    format_code,
    normalize_code,
    validate_rows,
)
from customs_rag.corpus.schemas import ChunkDraft

SNAPSHOT_ID = "snap_test_0001"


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


def _row(code: str, level: str, **overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "record_id": f"rec_{code}",
        "record_hash": f"hash_{code}",
        "code": code,
        "formatted_code": _format(code),
        "level": level,
        "hs2": code[:2] if len(code) >= 2 else None,
        "hs4": code[:4] if len(code) >= 4 else None,
        "hs6": code[:6] if len(code) >= 6 else None,
        "fraccion8": code[:8] if len(code) >= 8 else None,
        "nico10": code if len(code) == 10 else None,
        "description": "Leche en polvo o en pastillas.",
        "unit_name": None,
        "igi_text": None,
        "igi_kind": None,
        "igi_value": None,
        "ige_text": None,
        "ige_kind": None,
        "ige_value": None,
    }
    row.update(overrides)
    return row


def _hierarchy() -> list[dict[str, Any]]:
    return [
        _row("04", "hs2", description="Leche y productos lácteos."),
        _row("0402", "hs4"),
        _row("040210", "hs6"),
        _row(
            "04021001",
            "fraccion8",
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
            description="Las demás.",
            igi_text="AMX (10%+0.36 Dls por Kg de azúcar)",
            igi_kind="compuesta",
            igi_value=None,
        ),
        _row("0402100101", "nico10", description="Leche en polvo o en pastillas, descremada."),
    ]


# --- normalize_code / format_code / code_level ------------------------------


@pytest.mark.parametrize(
    ("raw", "digits"),
    [
        ("04", "04"),
        ("0402", "0402"),
        ("04.02", "0402"),
        ("0402.10", "040210"),
        ("0402.10.01", "04021001"),
        ("04021001", "04021001"),
        ("0402.10.01 01", "0402100101"),
        ("0402100101", "0402100101"),
    ],
)
def test_normalize_code_strips_dots_and_spaces(raw: str, digits: str) -> None:
    assert normalize_code(raw) == digits


@pytest.mark.parametrize("raw", ["", "   ", "0402.1O01", "04-02", "ABCD", "0402.10.0X"])
def test_normalize_code_rejects_non_digit_codes(raw: str) -> None:
    with pytest.raises(ValueError):
        normalize_code(raw)


@pytest.mark.parametrize(
    ("raw", "formatted"),
    [
        ("04", "04"),
        ("0402", "04.02"),
        ("040210", "0402.10"),
        ("04021001", "0402.10.01"),
        ("0402.10.01", "0402.10.01"),
        ("0402100101", "0402.10.01 01"),
        ("0402.10.01 01", "0402.10.01 01"),
    ],
)
def test_format_code_rules_per_level(raw: str, formatted: str) -> None:
    assert format_code(raw) == formatted


@pytest.mark.parametrize("raw", ["0", "040", "04021", "0402100", "040210010"])
def test_format_code_rejects_unknown_lengths(raw: str) -> None:
    with pytest.raises(ValueError):
        format_code(raw)


@pytest.mark.parametrize(
    ("code", "level"),
    [
        ("04", "hs2"),
        ("0402", "hs4"),
        ("04.02", "hs4"),
        ("040210", "hs6"),
        ("04021001", "fraccion8"),
        ("0402.10.01", "fraccion8"),
        ("0402100101", "nico10"),
        ("0402.10.01 01", "nico10"),
    ],
)
def test_code_level_maps_length_to_level(code: str, level: str) -> None:
    assert code_level(code) == level


@pytest.mark.parametrize("code", ["0", "040", "04021", "0402100", "040210010"])
def test_code_level_rejects_unknown_lengths(code: str) -> None:
    with pytest.raises(ValueError):
        code_level(code)


# --- validate_rows ----------------------------------------------------------


def _errors(result: Any) -> list[str]:
    """Accept either a list of messages or an object exposing ``.errors``."""
    raw = getattr(result, "errors", result)
    if isinstance(raw, dict):
        raw = list(raw.values())
    return [str(item) for item in raw]


def _ids(items: Any) -> list[str]:
    """Chunk ids from drafts (``.id``) or dicts (``id``/``chunk_id``)."""
    found: list[str] = []
    for item in items:
        if isinstance(item, dict):
            found.append(str(item.get("id") or item.get("chunk_id")))
        else:
            found.append(str(item.id))
    return found


def test_validate_rows_accepts_a_consistent_hierarchy() -> None:
    assert _errors(validate_rows(_hierarchy())) == []


def test_validate_rows_rejects_an_unknown_level() -> None:
    row = _row("04021001", "hs3")
    errors = _errors(validate_rows([row]))
    assert errors, "an unknown level must be rejected"
    assert "hs3" in " ".join(errors)


def test_validate_rows_rejects_a_level_that_does_not_match_the_code_length() -> None:
    rows = _hierarchy()
    rows[1] = _row("0402", "hs6")
    errors = _errors(validate_rows(rows))
    assert errors, "a code whose length contradicts its level must be rejected"
    assert "0402" in " ".join(errors)


def test_validate_rows_rejects_a_code_with_non_digit_characters() -> None:
    rows = _hierarchy()
    rows[3] = _row("0402A001", "fraccion8")
    assert _errors(validate_rows(rows))


def test_validate_rows_rejects_a_code_of_the_wrong_length_for_its_level() -> None:
    rows = _hierarchy()
    rows[3] = _row("0402100", "fraccion8")
    errors = _errors(validate_rows(rows))
    assert errors
    assert "0402100" in " ".join(errors)


def test_validate_rows_rejects_a_broken_prefix_chain() -> None:
    rows = _hierarchy()
    rows[3] = _row("04021001", "fraccion8", hs4="0403")
    errors = _errors(validate_rows(rows))
    assert errors, "a fraccion8 whose hs4 differs from code[:4] must be rejected"
    combined = " ".join(errors)
    assert "04021001" in combined or "hs4" in combined


def test_validate_rows_rejects_a_nico_whose_fraccion8_differs() -> None:
    rows = _hierarchy()
    rows[5] = _row("0402100101", "nico10", fraccion8="04021099")
    assert _errors(validate_rows(rows))


def test_validate_rows_rejects_a_nico_whose_hs6_differs() -> None:
    rows = _hierarchy()
    rows[5] = _row("0402100101", "nico10", hs6="040211")
    assert _errors(validate_rows(rows))


@pytest.mark.parametrize(
    "kind", ["ad_valorem", "exento", "prohibida", "especifica", "compuesta", "desconocida"]
)
def test_validate_rows_accepts_every_allowed_rate_kind(kind: str) -> None:
    rows = _hierarchy()
    igi_value = 45.0 if kind == "ad_valorem" else None
    rows[3] = _row(
        "04021001",
        "fraccion8",
        igi_text="45" if kind == "ad_valorem" else "Ex." if kind == "exento" else "N/A",
        igi_kind=kind,
        igi_value=igi_value,
        ige_kind="exento",
        ige_value=0.0,
    )
    assert _errors(validate_rows(rows)) == []


def test_validate_rows_rejects_an_unknown_rate_kind() -> None:
    rows = _hierarchy()
    rows[3] = _row("04021001", "fraccion8", igi_text="45", igi_kind="mixto_raro")
    errors = _errors(validate_rows(rows))
    assert errors
    assert "mixto_raro" in " ".join(errors)


def test_validate_rows_rejects_an_unknown_ige_kind() -> None:
    rows = _hierarchy()
    rows[3] = _row("04021001", "fraccion8", ige_text="Ex.", ige_kind="gratis")
    assert _errors(validate_rows(rows))


@pytest.mark.parametrize("kind", ["compuesta", "especifica", "prohibida", "desconocida"])
def test_validate_rows_requires_a_null_value_for_non_decimal_rate_kinds(kind: str) -> None:
    rows = _hierarchy()
    rows[3] = _row(
        "04021001",
        "fraccion8",
        igi_text="AMX (10%+0.36 Dls por Kg de azúcar)",
        igi_kind=kind,
        igi_value=10.5,
    )
    errors = _errors(validate_rows(rows))
    assert errors, f"igi_value must be null for igi_kind={kind}"
    assert "igi_value" in " ".join(errors)


@pytest.mark.parametrize("kind", ["compuesta", "especifica", "prohibida", "desconocida"])
def test_validate_rows_accepts_a_null_value_for_non_decimal_rate_kinds(kind: str) -> None:
    rows = _hierarchy()
    rows[3] = _row(
        "04021001",
        "fraccion8",
        igi_text="AMX (10%+0.36 Dls por Kg de azúcar)",
        igi_kind=kind,
        igi_value=None,
    )
    assert _errors(validate_rows(rows)) == []


def test_validate_rows_reports_every_bad_row() -> None:
    rows = _hierarchy()
    rows[1] = _row("0402", "hs6")
    rows[5] = _row("0402100101", "nico10", fraccion8="04021099")
    errors = _errors(validate_rows(rows))
    assert len(errors) >= 2


# --- clean_chunks -----------------------------------------------------------


def _draft(chunk_id: str, text: str, *, document_id: str | None = None) -> ChunkDraft:
    return ChunkDraft(
        id=chunk_id,
        document_id=document_id or f"doc_{chunk_id}",
        text=text,
        token_count=max(1, len(text.split())),
        metadata={"chunk_id": chunk_id, "snapshot_id": SNAPSHOT_ID},
        chunk_hash=chunk_hash(" ".join(text.split())),
    )


def test_clean_chunks_returns_a_clean_report() -> None:
    report = clean_chunks([_draft("chunk_a", "Leche en polvo o en pastillas.")])
    assert isinstance(report, CleanReport)
    assert _ids(report.valid) == ["chunk_a"]
    assert _ids(report.quarantined) == []
    assert _ids(report.discarded) == []


def test_clean_chunks_collapses_whitespace_and_strips_control_characters() -> None:
    draft = _draft("chunk_a", "  Leche\x00   en\tpolvo\n\n\no en pastillas.  ")
    report = clean_chunks([draft])
    assert _ids(report.valid) == ["chunk_a"]
    cleaned = report.valid[0]
    assert cleaned.text == "Leche en polvo o en pastillas."
    assert cleaned.chunk_hash == chunk_hash(cleaned.text)


def test_clean_chunks_keeps_punctuation() -> None:
    text = "Leche en polvo, en pastillas; 1.5% de grasa (descremada) — según la nota 1."
    report = clean_chunks([_draft("chunk_a", text)])
    assert report.valid[0].text == text


def test_clean_chunks_drops_duplicate_chunk_hashes() -> None:
    first = _draft("chunk_a", "Leche en polvo o en pastillas.")
    duplicate = _draft("chunk_b", "Leche en polvo o en pastillas.")
    report = clean_chunks([first, duplicate])
    assert _ids(report.valid) == ["chunk_a"]
    assert _ids(report.discarded) == ["chunk_b"]
    assert _ids(report.quarantined) == []


def test_clean_chunks_drops_duplicates_that_differ_only_in_whitespace() -> None:
    first = _draft("chunk_a", "Leche en polvo o en pastillas.")
    duplicate = _draft("chunk_b", "Leche   en polvo o en\npastillas.")
    report = clean_chunks([first, duplicate])
    assert _ids(report.valid) == ["chunk_a"]
    assert _ids(report.discarded) == ["chunk_b"]


def test_clean_chunks_quarantines_empty_text() -> None:
    empty = _draft("chunk_empty", "   \t\n ")
    good = _draft("chunk_a", "Leche en polvo o en pastillas.")
    report = clean_chunks([empty, good])
    assert _ids(report.quarantined) == ["chunk_empty"]
    assert _ids(report.valid) == ["chunk_a"]
    assert _ids(report.discarded) == []


def test_clean_chunks_keeps_non_duplicate_texts() -> None:
    a = _draft("chunk_a", "Leche en polvo o en pastillas.")
    b = _draft("chunk_b", "Leche en polvo o en pastillas, descremada.")
    report = clean_chunks([a, b])
    assert _ids(report.valid) == ["chunk_a", "chunk_b"]
    assert _ids(report.discarded) == []
    assert _ids(report.quarantined) == []
