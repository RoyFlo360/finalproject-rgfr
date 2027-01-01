"""Unit tests: query normalization, visible length, accent folding."""

from __future__ import annotations

import pytest

from customs_rag.shared.text import fold_text, normalize_query, visible_length

INVISIBLE_CHARACTERS = ["\u200b", "\u200c", "\u200d", "\u200e", "\u200f", "\ufeff"]


@pytest.mark.parametrize("char", INVISIBLE_CHARACTERS)
def test_zero_width_characters_are_stripped(char: str) -> None:
    assert normalize_query(f"leche{char} en polvo") == "leche en polvo"


def test_all_invisible_characters_are_stripped_together() -> None:
    raw = "le\u200bche\u200c en\u200d po\u200el\u200fvo\ufeff"
    assert normalize_query(raw) == "leche en polvo"


def test_normalize_collapses_whitespace_and_trims() -> None:
    assert normalize_query("  leche   en\n\tpolvo  ") == "leche en polvo"


def test_normalize_preserves_case() -> None:
    assert normalize_query("Leche EN Polvo") == "Leche EN Polvo"


def test_normalize_empty_and_invisible_only_inputs() -> None:
    assert normalize_query("   \t\n ") == ""
    assert normalize_query("\u200b\ufeff") == ""


@pytest.mark.parametrize(
    ("text", "expected"),
    [("123456789", 9), ("1234567890", 10), ("12345678901", 11)],
)
def test_visible_length_boundaries(text: str, expected: int) -> None:
    assert visible_length(text) == expected


def test_visible_length_ignores_surrounding_whitespace() -> None:
    assert visible_length("   abc   ") == 3


def test_visible_length_ignores_invisible_characters() -> None:
    assert visible_length("abc\u200b\u200b\ufeff") == 3
    assert visible_length("12345678\u200b9") == 9
    assert visible_length("12345678\u200b90") == 10


def test_visible_length_of_empty_and_whitespace_only() -> None:
    assert visible_length("") == 0
    assert visible_length("    \t\n") == 0


def test_fold_text_strips_accents_and_lowercases() -> None:
    assert fold_text("Azúcar") == "azucar"
    assert fold_text("CLASIFICACIÓN Arancelaria") == "clasificacion arancelaria"
    assert fold_text("Leche en polvo o en pastillas.") == "leche en polvo o en pastillas."
    assert fold_text("Ñandú") == "nandu"


def test_fold_text_is_idempotent() -> None:
    once = fold_text("Clasificación de Mercancías")
    assert fold_text(once) == once
