"""Parse the General Interpretation Rules and Complementary Rules from the LIGIE PDF."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

GirKind = Literal["gir", "rc"]

FIRST_PRINTED_PAGE = 848
LAST_PRINTED_PAGE = 854
TOTAL_PAGES = 894

_RUNNING_HEADER_TOKENS: tuple[str, ...] = (
    "LEY DE LOS IMPUESTOS GENERALES DE IMPORTACIÓN Y DE EXPORTACIÓN",
    "CÁMARA DE DIPUTADOS DEL H. CONGRESO DE LA UNIÓN",
    "Secretaría General",
    "Secretaría de Servicios Parlamentarios",
    "Última Reforma DOF",
    "de 894",
)
_GIR_MARKER_RE = re.compile(r"^I\.\s*Reglas Generales\.?$")
_RC_MARKER_RE = re.compile(r"^II\.\s*Reglas Complementarias\.?$")
_GIR_ITEM_RE = re.compile(r"^\s*(\d+)\.\s*(.*)$")
_RC_ITEM_RE = re.compile(r"^\s*(\d+)ª\s*(.*)$")
_WHITESPACE_RE = re.compile(r"\s+")
_GIR_EXPECTED = tuple(range(1, 7))
_RC_EXPECTED = tuple(range(1, 11))


@dataclass
class GirRule:
    """One General Interpretation Rule (``gir``) or Complementary Rule (``rc``)."""

    kind: GirKind
    number: int
    text: str
    page: int
    label: str


def _gir_label(number: int) -> str:
    return f"Regla General Interpretativa {number}"


def _rc_label(number: int) -> str:
    return f"Regla Complementaria {number}ª"


def _is_header_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    return any(token in stripped for token in _RUNNING_HEADER_TOKENS)


def _read_numbered_lines(pdf_path: Path) -> list[tuple[int, str]]:
    from pypdf import PdfReader

    reader = PdfReader(str(pdf_path))
    if len(reader.pages) < LAST_PRINTED_PAGE:
        raise ValueError(
            f"PDF {pdf_path} has {len(reader.pages)} pages; expected at least {LAST_PRINTED_PAGE}"
        )
    collected: list[tuple[int, str]] = []
    for printed_page in range(FIRST_PRINTED_PAGE, LAST_PRINTED_PAGE + 1):
        page_text = reader.pages[printed_page - 1].extract_text() or ""
        for line in page_text.splitlines():
            if _is_header_line(line):
                continue
            collected.append((printed_page, line))
    return collected


def _collapse(parts: list[str]) -> str:
    return _WHITESPACE_RE.sub(" ", " ".join(parts)).strip()


def _extract_section(
    lines: list[tuple[int, str]],
    *,
    item_re: re.Pattern[str],
    expected: tuple[int, ...],
    kind: GirKind,
) -> list[GirRule]:
    rules: list[GirRule] = []
    current_number: int | None = None
    current_page = 0
    current_parts: list[str] = []
    next_expected = 0

    def flush() -> None:
        if current_number is None:
            return
        text = _collapse(current_parts)
        label = _gir_label(current_number) if kind == "gir" else _rc_label(current_number)
        rules.append(
            GirRule(
                kind=kind,
                number=current_number,
                text=text,
                page=current_page,
                label=label,
            )
        )

    for page, line in lines:
        match = item_re.match(line)
        if match and next_expected < len(expected) and int(match.group(1)) == expected[next_expected]:
            flush()
            current_number = expected[next_expected]
            current_page = page
            current_parts = [match.group(2)]
            next_expected += 1
            continue
        if current_number is not None:
            current_parts.append(line)
    flush()
    return rules


def parse_gir_rules(pdf_path: Path) -> list[GirRule]:
    """Extract 6 GIRs and 10 complementary rules from printed pages 848–854."""
    lines = _read_numbered_lines(pdf_path)
    gir_index = next(
        (index for index, (_, line) in enumerate(lines) if _GIR_MARKER_RE.match(line.strip())),
        None,
    )
    rc_index = next(
        (index for index, (_, line) in enumerate(lines) if _RC_MARKER_RE.match(line.strip())),
        None,
    )
    if gir_index is None or rc_index is None or rc_index <= gir_index:
        raise ValueError(
            f"GIR/complementary section markers not found in {pdf_path} "
            f"(pages {FIRST_PRINTED_PAGE}-{LAST_PRINTED_PAGE})"
        )
    gir_lines = lines[gir_index + 1 : rc_index]
    rc_lines = lines[rc_index + 1 :]
    gir_rules = _extract_section(
        gir_lines, item_re=_GIR_ITEM_RE, expected=_GIR_EXPECTED, kind="gir"
    )
    rc_rules = _extract_section(rc_lines, item_re=_RC_ITEM_RE, expected=_RC_EXPECTED, kind="rc")
    if len(gir_rules) != len(_GIR_EXPECTED) or len(rc_rules) != len(_RC_EXPECTED):
        raise ValueError(
            f"expected 6 GIR and 10 complementary rules in {pdf_path}, "
            f"found {len(gir_rules)} and {len(rc_rules)}"
        )
    return gir_rules + rc_rules
