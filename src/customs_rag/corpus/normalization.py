"""Corpus normalization, row validation and chunk cleaning helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from customs_rag.corpus.chunking import chunk_hash, token_count
from customs_rag.corpus.schemas import ChunkDraft

_LEVEL_BY_LEN: dict[int, str] = {2: "hs2", 4: "hs4", 6: "hs6", 8: "fraccion8", 10: "nico10"}
_LEN_BY_LEVEL: dict[str, int] = {level: length for length, level in _LEVEL_BY_LEN.items()}
RATE_KINDS: frozenset[str] = frozenset(
    {"ad_valorem", "exento", "prohibida", "especifica", "compuesta", "desconocida"}
)
DECIMAL_RATE_KINDS: frozenset[str] = frozenset({"ad_valorem", "exento"})
_PREFIX_COLUMNS: tuple[tuple[str, int], ...] = (
    ("hs2", 2),
    ("hs4", 4),
    ("hs6", 6),
    ("fraccion8", 8),
    ("nico10", 10),
)
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_WHITESPACE_RE = re.compile(r"\s+")


def normalize_code(code: str) -> str:
    """Return the digits-only tariff code (dots and spaces removed)."""
    if not isinstance(code, str):
        raise ValueError(f"code must be a string: {code!r}")
    digits = re.sub(r"[.\s]", "", code)
    if not digits or not digits.isdigit():
        raise ValueError(f"invalid tariff code: {code!r}")
    if len(digits) not in _LEVEL_BY_LEN:
        raise ValueError(f"invalid tariff code length: {code!r}")
    return digits


def format_code(raw: str) -> str:
    """Format a tariff code with dots per LIGIE level (2/4/6/8/10 digits)."""
    digits = normalize_code(raw)
    length = len(digits)
    if length == 2:
        return digits
    if length == 4:
        return f"{digits[:2]}.{digits[2:]}"
    if length == 6:
        return f"{digits[:4]}.{digits[4:]}"
    if length == 8:
        return f"{digits[:4]}.{digits[4:6]}.{digits[6:]}"
    return f"{digits[:4]}.{digits[4:6]}.{digits[6:8]} {digits[8:]}"


def code_level(code: str) -> str:
    """Map a tariff code to its level by digit length."""
    return _LEVEL_BY_LEN[len(normalize_code(code))]


def validate_rows(rows: list[dict[str, Any]]) -> list[str]:
    """Return one message per validation problem found across the rows."""
    errors: list[str] = []
    for row in rows:
        errors.extend(_validate_row(row))
    return errors


def _validate_row(row: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    code = row.get("code")
    level = row.get("level")
    if not isinstance(level, str) or level not in _LEN_BY_LEVEL:
        errors.append(f"{code!r}: unknown level {level!r}")
        return errors
    if not isinstance(code, str) or not code.isdigit():
        errors.append(f"{code!r}: code must contain only digits")
        return errors
    expected_len = _LEN_BY_LEVEL[level]
    if len(code) != expected_len:
        errors.append(f"{code}: code length {len(code)} does not match level {level}")
        return errors
    for column, prefix_len in _PREFIX_COLUMNS:
        value = row.get(column)
        if value is None:
            continue
        expected = code[:prefix_len] if len(code) >= prefix_len else None
        if expected is None or str(value) != expected:
            errors.append(
                f"{code}: {column}={value!r} does not match code prefix {expected!r}"
            )
    for prefix in ("igi", "ige"):
        kind = row.get(f"{prefix}_kind")
        value = row.get(f"{prefix}_value")
        if kind is None:
            continue
        if not isinstance(kind, str) or kind not in RATE_KINDS:
            errors.append(f"{code}: unknown {prefix}_kind {kind!r}")
            continue
        if kind not in DECIMAL_RATE_KINDS and value is not None:
            errors.append(f"{code}: {prefix}_value must be null for {prefix}_kind={kind}")
    return errors


def clean_text(text: str | None) -> str:
    """Strip control characters, collapse whitespace and trim."""
    if not text:
        return ""
    return _WHITESPACE_RE.sub(" ", _CONTROL_RE.sub("", text)).strip()


@dataclass
class CleanReport:
    """Routing result of ``clean_chunks``: kept, quarantined and discarded chunks."""

    valid: list[ChunkDraft] = field(default_factory=list)
    quarantined: list[ChunkDraft] = field(default_factory=list)
    discarded: list[ChunkDraft] = field(default_factory=list)

    @property
    def valid_count(self) -> int:
        return len(self.valid)

    @property
    def quarantined_count(self) -> int:
        return len(self.quarantined)

    @property
    def discarded_count(self) -> int:
        return len(self.discarded)


def clean_chunks(chunks: list[ChunkDraft]) -> CleanReport:
    """Clean chunk text; quarantine empty chunks and discard duplicate hashes."""
    report = CleanReport()
    seen_hashes: set[str] = set()
    for chunk in chunks:
        cleaned = clean_text(chunk.text)
        if not cleaned:
            report.quarantined.append(chunk)
            continue
        digest = chunk_hash(cleaned)
        if digest in seen_hashes:
            report.discarded.append(chunk)
            continue
        seen_hashes.add(digest)
        report.valid.append(
            chunk.model_copy(
                update={
                    "text": cleaned,
                    "chunk_hash": digest,
                    "token_count": token_count(cleaned),
                }
            )
        )
    return report
