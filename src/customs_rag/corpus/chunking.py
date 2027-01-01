"""Deterministic chunk text, ids and metadata for every corpus chunk kind."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from customs_rag.corpus.gir_parser import GirRule
from customs_rag.corpus.schemas import (
    REQUIRED_CHUNK_METADATA_KEYS,
    ChunkDraft,
    DocumentDraft,
)

NODE_STRATEGY = "hierarchical_structural"
UPLOAD_STRATEGY = "recursive"
UPLOAD_MAX_TOKENS = 400

_LEVEL_LABELS: dict[str, str] = {
    "hs2": "Capítulo",
    "hs4": "Partida",
    "hs6": "Subpartida",
    "fraccion8": "Fracción",
    "nico10": "NICO",
}
_LEVEL_LENGTHS: tuple[int, ...] = (2, 4, 6, 8)
_DECIMAL_RATE_KINDS = frozenset({"ad_valorem", "exento"})
_GIR_TITLE = "Ley de los Impuestos Generales de Importación y de Exportación (LIGIE consolidada)"
_WHITESPACE_RE = re.compile(r"\s+")

_ENCODING: Any = None
_ENCODING_TRIED = False


def _get_encoding() -> Any:
    global _ENCODING, _ENCODING_TRIED
    if not _ENCODING_TRIED:
        _ENCODING_TRIED = True
        try:
            import tiktoken

            _ENCODING = tiktoken.get_encoding("cl100k_base")
        except Exception:  # noqa: BLE001 - fallback to a rough length estimate
            _ENCODING = None
    return _ENCODING


def token_count(text: str) -> int:
    """Count cl100k tokens; fall back to ``len // 4`` when tiktoken is unavailable."""
    if not text:
        return 0
    encoding = _get_encoding()
    if encoding is not None:
        return len(encoding.encode(text))
    return max(1, len(text) // 4)


def _normalize_for_hash(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip()


def chunk_hash(text: str) -> str:
    """SHA-256 hex of the whitespace-normalized text."""
    return hashlib.sha256(_normalize_for_hash(text).encode("utf-8")).hexdigest()


def _format_fallback(code: str) -> str:
    length = len(code)
    if length == 2:
        return code
    if length == 4:
        return f"{code[:2]}.{code[2:]}"
    if length == 6:
        return f"{code[:4]}.{code[4:]}"
    if length == 8:
        return f"{code[:4]}.{code[4:6]}.{code[6:]}"
    if length == 10:
        return f"{code[:4]}.{code[4:6]}.{code[6:8]} {code[8:]}"
    return code


def _formatted(row: dict[str, Any]) -> str:
    value = row.get("formatted_code")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return _format_fallback(str(row.get("code") or ""))


def _description(row: dict[str, Any]) -> str:
    value = row.get("description")
    return str(value).strip() if value is not None else ""


def _node_line(row: dict[str, Any]) -> str:
    level = str(row.get("level") or "")
    label = _LEVEL_LABELS.get(level, "Código")
    return f"{label} {_formatted(row)}: {_description(row)}"


def chunk_node_text(row: dict[str, Any], ancestors: list[dict[str, Any]]) -> str:
    """Ancestor path lines, own line and unit — never rates."""
    ordered = sorted(ancestors, key=lambda item: len(str(item.get("code") or "")))
    lines = [_node_line(ancestor) for ancestor in ordered]
    lines.append(_node_line(row))
    unit_name = row.get("unit_name")
    if unit_name:
        lines.append(f"Unidad: {unit_name}")
    return "\n".join(lines)


def _required_defaults() -> dict[str, Any]:
    return {key: None for key in REQUIRED_CHUNK_METADATA_KEYS}


def _rate_value(kind: Any, value: Any) -> float | None:
    if value is None or kind not in _DECIMAL_RATE_KINDS:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _source_fields(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_document_id": row.get("source_document_id")
        or row.get("primary_source_document_id"),
        "source_authority": row.get("source_authority")
        or row.get("primary_source_authority"),
        "source_url": row.get("source_url") or row.get("primary_source_url"),
        "source_sha256": row.get("source_sha256"),
        "source_title": row.get("source_title"),
    }


def _parent_path(ancestors: list[dict[str, Any]]) -> list[dict[str, str]]:
    ordered = sorted(ancestors, key=lambda item: len(str(item.get("code") or "")))
    return [
        {
            "level": str(ancestor.get("level") or ""),
            "code": str(ancestor.get("code") or ""),
            "description": _description(ancestor),
        }
        for ancestor in ordered
    ]


def _make_chunk(
    *,
    chunk_id: str,
    document_id: str,
    text: str,
    metadata: dict[str, Any],
) -> ChunkDraft:
    digest = chunk_hash(text)
    metadata["chunk_id"] = chunk_id
    metadata["document_id"] = document_id
    metadata["chunk_hash"] = digest
    return ChunkDraft(
        id=chunk_id,
        document_id=document_id,
        text=text,
        token_count=token_count(text),
        metadata=metadata,
        chunk_hash=digest,
    )


def build_node_chunks(rows: list[dict[str, Any]], snapshot_id: str) -> list[ChunkDraft]:
    """One chunk per tariff row with its ancestor path in text and metadata."""
    by_code = {str(row.get("code")): row for row in rows}
    chunks: list[ChunkDraft] = []
    for row in rows:
        code = str(row.get("code") or "")
        ancestors = [
            by_code[code[:length]]
            for length in _LEVEL_LENGTHS
            if len(code) > length and code[:length] in by_code
        ]
        text = chunk_node_text(row, ancestors)
        metadata = _required_defaults()
        metadata.update(
            {
                "kind": "tariff_node",
                "strategy": NODE_STRATEGY,
                "level": row.get("level"),
                "code": code,
                "formatted_code": _formatted(row),
                "description": _description(row),
                "parent_path": _parent_path(ancestors),
                "igi_text": row.get("igi_text"),
                "igi_kind": row.get("igi_kind"),
                "igi_value": _rate_value(row.get("igi_kind"), row.get("igi_value")),
                "ige_text": row.get("ige_text"),
                "ige_kind": row.get("ige_kind"),
                "ige_value": _rate_value(row.get("ige_kind"), row.get("ige_value")),
                "unit_code": row.get("unit_code"),
                "unit_name": row.get("unit_name"),
                "ligie_version": row.get("ligie_version"),
                "dataset_version": row.get("dataset_version"),
                "record_id": row.get("record_id"),
                "record_hash": row.get("record_hash"),
                "effective_from": row.get("effective_from"),
                "effective_to": row.get("effective_to"),
                "rate_effective_from": row.get("rate_effective_from"),
                "rate_effective_to": row.get("rate_effective_to"),
                "validity_basis": row.get("validity_basis"),
                "snapshot_id": snapshot_id,
            }
        )
        metadata.update(_source_fields(row))
        chunks.append(
            _make_chunk(
                chunk_id=f"chunk_node_{code}",
                document_id=f"doc_node_{code}",
                text=text,
                metadata=metadata,
            )
        )
    return chunks


def build_note_chunks(notes: list[dict[str, Any]], snapshot_id: str) -> list[ChunkDraft]:
    """One chunk per national note."""
    chunks: list[ChunkDraft] = []
    for note in notes:
        chapter = str(note.get("chapter") or "").strip()
        note_number = str(note.get("note_number") or "").strip()
        scope_type = str(note.get("scope_type") or "chapter").strip()
        scope_value = str(note.get("scope_value") or "").strip()
        text_body = str(note.get("text") or "").strip()
        suffix = (
            ""
            if scope_type in {"", "chapter"}
            else f"_{scope_type}_{re.sub(r'[^A-Za-z0-9]+', '', scope_value)}"
        )
        if scope_type in {"", "chapter"}:
            text = f"Nota nacional del Capítulo {chapter}, nota {note_number}: {text_body}"
        else:
            text = (
                f"Nota nacional de la Sección {scope_value} (Capítulo {chapter}), "
                f"nota {note_number}: {text_body}"
            )
        metadata = _required_defaults()
        metadata.update(
            {
                "kind": "national_note",
                "strategy": NODE_STRATEGY,
                "description": text_body,
                "parent_path": [],
                "code": chapter,
                "chapter": chapter,
                "note_number": note_number,
                "scope_type": scope_type,
                "scope_value": scope_value,
                "applicability_basis": note.get("applicability_basis"),
                "national_note_id": note.get("national_note_id"),
                "national_note_version_id": note.get("national_note_version_id"),
                "source_document_id": note.get("source_document_id"),
                "source_authority": note.get("source_authority"),
                "source_url": note.get("source_url"),
                "source_sha256": note.get("source_sha256"),
                "source_title": note.get("source_title"),
                "section": scope_value or chapter,
                "effective_from": note.get("effective_from"),
                "effective_to": note.get("effective_to"),
                "snapshot_id": snapshot_id,
            }
        )
        chunks.append(
            _make_chunk(
                chunk_id=f"chunk_note_{chapter}_{note_number}{suffix}",
                document_id=f"doc_note_{chapter}_{note_number}{suffix}",
                text=text,
                metadata=metadata,
            )
        )
    return chunks


def build_nom_chunks(noms: list[dict[str, Any]], snapshot_id: str) -> list[ChunkDraft]:
    """One chunk per NOM requirement row."""
    chunks: list[ChunkDraft] = []
    for nom in noms:
        requirement_id = str(nom.get("nom_requirement_id") or "")
        short_id = requirement_id[:12]
        fraction8 = str(nom.get("fraction8") or "")
        formatted = _format_fallback(fraction8)
        scope = str(nom.get("scope") or "").strip()
        head = (
            f"Requisito NOM para la fracción {formatted} — {nom.get('nom')} "
            f"(numeral {nom.get('numeral')}, {nom.get('numeral_meaning')})"
        )
        text = head
        if scope:
            text += f", alcance: {scope}"
        if nom.get("annex_page") is not None:
            text += f", Anexo 2.4.1 p. {nom.get('annex_page')}"
        metadata = _required_defaults()
        metadata.update(
            {
                "kind": "nom_requirement",
                "strategy": NODE_STRATEGY,
                "level": "fraccion8",
                "code": fraction8,
                "formatted_code": formatted,
                "description": scope or str(nom.get("nom") or ""),
                "parent_path": [],
                "nom_requirement_id": requirement_id,
                "nom": nom.get("nom"),
                "numeral": nom.get("numeral"),
                "numeral_meaning": nom.get("numeral_meaning"),
                "section": nom.get("section"),
                "scope": scope or None,
                "nico_json": nom.get("nico_json"),
                "annex_page": nom.get("annex_page"),
                "page": nom.get("annex_page"),
                "source_document_id": nom.get("source_document_id"),
                "source_authority": nom.get("source_authority"),
                "source_url": nom.get("source_url"),
                "source_sha256": nom.get("source_sha256"),
                "source_title": nom.get("source_title"),
                "snapshot_id": snapshot_id,
            }
        )
        chunks.append(
            _make_chunk(
                chunk_id=f"chunk_nom_{short_id}",
                document_id=f"doc_nom_{short_id}",
                text=text,
                metadata=metadata,
            )
        )
    return chunks


def build_gir_chunks(
    rules: list[GirRule], snapshot_id: str, pdf_sha: str
) -> list[ChunkDraft]:
    """One chunk per general interpretation rule and complementary rule."""
    chunks: list[ChunkDraft] = []
    for rule in rules:
        prefix = "gir" if rule.kind == "gir" else "rc"
        code = f"{prefix.upper()}-{rule.number}"
        section = (
            "Reglas Generales" if rule.kind == "gir" else "Reglas Complementarias"
        )
        text = f"{rule.label} — {rule.text.strip()}"
        metadata = _required_defaults()
        metadata.update(
            {
                "kind": "gir_rule",
                "strategy": NODE_STRATEGY,
                "code": code,
                "formatted_code": code,
                "description": rule.text.strip(),
                "parent_path": [],
                "rule_kind": rule.kind,
                "rule_number": rule.number,
                "label": rule.label,
                "page": rule.page,
                "section": section,
                "source_sha256": pdf_sha,
                "source_title": _GIR_TITLE,
                "source_document_id": f"source-ligie-{pdf_sha[:12]}" if pdf_sha else None,
                "snapshot_id": snapshot_id,
            }
        )
        chunks.append(
            _make_chunk(
                chunk_id=f"chunk_{prefix}_{rule.number}",
                document_id="doc_gir",
                text=text,
                metadata=metadata,
            )
        )
    return chunks


def _split_long(text: str, max_tokens: int) -> list[str]:
    words = text.split()
    parts: list[str] = []
    buffer = ""
    for word in words:
        candidate = f"{buffer} {word}".strip()
        if buffer and token_count(candidate) > max_tokens:
            parts.append(buffer)
            buffer = word
        else:
            buffer = candidate
    if buffer:
        parts.append(buffer)
    return parts


def _split_text(text: str, max_tokens: int = UPLOAD_MAX_TOKENS) -> list[str]:
    paragraphs = [
        paragraph.strip()
        for paragraph in re.split(r"\n\s*\n", text)
        if paragraph.strip()
    ]
    if not paragraphs:
        stripped = text.strip()
        return _split_long(stripped, max_tokens) if stripped else []
    chunks: list[str] = []
    current: list[str] = []
    current_tokens = 0
    for paragraph in paragraphs:
        paragraph_tokens = token_count(paragraph)
        if paragraph_tokens > max_tokens:
            if current:
                chunks.append("\n\n".join(current))
                current = []
                current_tokens = 0
            chunks.extend(_split_long(paragraph, max_tokens))
            continue
        if current and current_tokens + paragraph_tokens > max_tokens:
            chunks.append("\n\n".join(current))
            current = []
            current_tokens = 0
        current.append(paragraph)
        current_tokens += paragraph_tokens
    if current:
        chunks.append("\n\n".join(current))
    return chunks


def build_upload_chunks(
    filename: str, text: str, sha256: str, snapshot_id: str
) -> list[ChunkDraft]:
    """Recursively split an uploaded document into chunks under one document id."""
    short = sha256[:12]
    document_id = f"doc_upload_{short}"
    parts = _split_text(text)
    chunks: list[ChunkDraft] = []
    total = len(parts)
    for index, part in enumerate(parts, start=1):
        metadata = _required_defaults()
        metadata.update(
            {
                "kind": "uploaded_doc",
                "strategy": UPLOAD_STRATEGY,
                "description": None,
                "parent_path": [],
                "filename": filename,
                "chunk_index": index,
                "chunk_count": total,
                "source_sha256": sha256,
                "source_title": filename,
                "snapshot_id": snapshot_id,
            }
        )
        chunks.append(
            _make_chunk(
                chunk_id=f"chunk_doc_{short}_{index}",
                document_id=document_id,
                text=part,
                metadata=metadata,
            )
        )
    return chunks


def _document_title(chunk: ChunkDraft) -> str:
    metadata = chunk.metadata
    kind = metadata.get("kind")
    if kind == "tariff_node":
        level = str(metadata.get("level") or "")
        label = _LEVEL_LABELS.get(level, "Código")
        return f"{label} {metadata.get('formatted_code')}: {metadata.get('description') or ''}".strip()
    if kind == "national_note":
        return chunk.text.split(": ", 1)[0]
    if kind == "nom_requirement":
        return f"{metadata.get('nom')} (numeral {metadata.get('numeral')})"
    if kind == "gir_rule":
        return str(metadata.get("label") or _GIR_TITLE)
    if kind == "uploaded_doc":
        return str(metadata.get("filename") or "Documento")
    return chunk.document_id


def build_documents(chunks: list[ChunkDraft]) -> list[DocumentDraft]:
    """One ``DocumentDraft`` per distinct ``document_id`` in the chunks."""
    documents: list[DocumentDraft] = []
    seen: set[str] = set()
    for chunk in chunks:
        if chunk.document_id in seen:
            continue
        seen.add(chunk.document_id)
        metadata = chunk.metadata
        kind = metadata.get("kind")
        title = (
            _GIR_TITLE
            if chunk.document_id == "doc_gir" and kind == "gir_rule"
            else _document_title(chunk)
        )
        documents.append(
            DocumentDraft(
                id=chunk.document_id,
                kind=kind or "uploaded_doc",
                title=title,
                source_document_id=metadata.get("source_document_id"),
                source_url=metadata.get("source_url"),
                source_sha256=metadata.get("source_sha256"),
                authority=metadata.get("source_authority"),
                metadata={
                    "kind": kind,
                    "code": metadata.get("code"),
                    "level": metadata.get("level"),
                    "snapshot_id": metadata.get("snapshot_id"),
                },
            )
        )
    return documents
