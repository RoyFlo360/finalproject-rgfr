"""Unit tests (real data): GIR and complementary rules parsed from the LIGIE PDF."""

from __future__ import annotations

import tarfile
from pathlib import Path

import pytest

from customs_rag.corpus.gir_parser import GirRule, parse_gir_rules
from tests.conftest import snapshot_dir

pytestmark = pytest.mark.real_data

PDF_MEMBER = "official-sources/ligie-consolidated.pdf"
RUNNING_HEADER_TOKENS = (
    "Última Reforma",
    "de 894",
    "CÁMARA DE DIPUTADOS",
    "LEY DE LOS IMPUESTOS GENERALES",
    "Secretaría de Servicios Parlamentarios",
    "Secretaría General",
)


def _extract_pdf(tmp_path: Path) -> Path:
    base = snapshot_dir()
    assert base is not None, "the real_data marker should have skipped this test"
    archive = base / "official-sources.tar.gz"
    assert archive.is_file(), f"missing {archive}"
    target = tmp_path / "ligie-consolidated.pdf"
    with tarfile.open(archive, "r:gz") as tar:
        extracted = tar.extractfile(PDF_MEMBER)
        assert extracted is not None, f"{PDF_MEMBER} not present in the archive"
        target.write_bytes(extracted.read())
    return target


@pytest.fixture(scope="module")
def rules(tmp_path_factory: pytest.TempPathFactory) -> list[GirRule]:
    pdf = _extract_pdf(tmp_path_factory.mktemp("gir"))
    return parse_gir_rules(pdf)


def _of_kind(rules: list[GirRule], kind: str) -> list[GirRule]:
    return sorted((rule for rule in rules if rule.kind == kind), key=lambda rule: rule.number)


def test_six_general_interpretation_rules(rules: list[GirRule]) -> None:
    gir = _of_kind(rules, "gir")
    assert [rule.number for rule in gir] == [1, 2, 3, 4, 5, 6]


def test_ten_complementary_rules(rules: list[GirRule]) -> None:
    rc = _of_kind(rules, "rc")
    assert [rule.number for rule in rc] == list(range(1, 11))


def test_only_the_two_expected_kinds(rules: list[GirRule]) -> None:
    assert {rule.kind for rule in rules} == {"gir", "rc"}
    assert len(rules) == 16


def test_general_rule_labels(rules: list[GirRule]) -> None:
    for rule in _of_kind(rules, "gir"):
        assert rule.label == f"Regla General Interpretativa {rule.number}"


def test_complementary_rule_labels(rules: list[GirRule]) -> None:
    for rule in _of_kind(rules, "rc"):
        assert rule.label == f"Regla Complementaria {rule.number}ª"


def test_pages_are_the_printed_numbers_between_848_and_854(rules: list[GirRule]) -> None:
    pages = [rule.page for rule in rules]
    assert all(isinstance(page, int) for page in pages)
    assert min(pages) == 848
    assert max(pages) == 854
    assert all(848 <= page <= 854 for page in pages)
    for rule in _of_kind(rules, "gir"):
        assert 848 <= rule.page <= 849, f"GIR {rule.number} is on printed page {rule.page}"
    for rule in _of_kind(rules, "rc"):
        assert 850 <= rule.page <= 854, f"RC {rule.number} is on printed page {rule.page}"


def test_texts_are_non_empty(rules: list[GirRule]) -> None:
    for rule in rules:
        assert rule.text.strip() == rule.text, f"{rule.label} text is not trimmed"
        assert len(rule.text) > 40, f"{rule.label} text is too short: {rule.text!r}"


@pytest.mark.parametrize("token", RUNNING_HEADER_TOKENS)
def test_texts_have_no_running_headers(rules: list[GirRule], token: str) -> None:
    for rule in rules:
        assert token not in rule.text, f"running header {token!r} leaked into {rule.label}"


def test_general_rule_three_mentions_the_most_specific_description(rules: list[GirRule]) -> None:
    rule_three = _of_kind(rules, "gir")[2]
    assert "descripción más específica" in rule_three.text


def test_general_rule_six_mentions_subheadings(rules: list[GirRule]) -> None:
    rule_six = _of_kind(rules, "gir")[5]
    assert "subpartidas" in rule_six.text


def test_general_rule_one_is_the_sections_and_chapters_rule(rules: list[GirRule]) -> None:
    rule_one = _of_kind(rules, "gir")[0]
    assert "Los títulos de las Secciones" in rule_one.text
    assert "valor indicativo" in rule_one.text


def test_complementary_rule_one_applies_the_general_rules_within_a_subheading(
    rules: list[GirRule],
) -> None:
    rc_one = _of_kind(rules, "rc")[0]
    assert "Reglas Generales" in rc_one.text
    assert "fracción arancelaria" in rc_one.text


def test_complementary_rule_ten_mentions_nico(rules: list[GirRule]) -> None:
    rc_ten = _of_kind(rules, "rc")[9]
    assert "identificación comercial" in rc_ten.text
    assert "NICO" in rc_ten.text
