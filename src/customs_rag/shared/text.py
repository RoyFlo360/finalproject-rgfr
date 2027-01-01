"""Query text normalization: invisible characters, whitespace, visible length."""

from __future__ import annotations

import re
import unicodedata

# Zero-width and invisible formatting characters (U+200B..U+200F, U+FEFF, U+2060).
_INVISIBLE_RE = re.compile(r"[\u200b-\u200f\u2060\ufeff\u00ad]")
_WHITESPACE_RE = re.compile(r"\s+")


def strip_invisible(text: str) -> str:
    """Remove zero-width and invisible characters."""
    return _INVISIBLE_RE.sub("", text)


def normalize_query(text: str) -> str:
    """Strip invisibles, collapse whitespace, trim. Does not change case."""
    cleaned = strip_invisible(text)
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def visible_length(text: str) -> int:
    """Length in visible characters after normalization (plan §4.6 1a)."""
    return len(normalize_query(text))


def fold_text(text: str) -> str:
    """Lower-case, strip diacritics: accent-insensitive comparison key."""
    lowered = text.lower()
    decomposed = unicodedata.normalize("NFKD", lowered)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))
