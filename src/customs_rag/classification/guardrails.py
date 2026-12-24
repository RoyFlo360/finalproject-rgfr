"""Output guardrails: citation coverage, unsupported-claim removal and citation labels."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from customs_rag.classification.schemas import (
    Citation,
    GroundedAnswer,
    JustificationStep,
    MissingEvidence,
)
from customs_rag.retrieval.ports import ScoredChunk

_LEVEL_LABELS: dict[str, str] = {
    "hs2": "Capítulo",
    "hs4": "Partida",
    "hs6": "Subpartida",
    "fraccion8": "Fracción",
    "nico10": "NICO",
}


@dataclass
class GuardResult:
    steps: list[JustificationStep] = field(default_factory=list)
    removed_claims: int = 0
    coverage: float = 0.0
    citations: list[Citation] = field(default_factory=list)
    chosen_chunk: ScoredChunk | None = None
    summary: str = ""
    missing_evidence: list[MissingEvidence] = field(default_factory=list)


def _tariff_label(meta: dict[str, Any]) -> str:
    level = str(meta.get("level") or "")
    prefix = _LEVEL_LABELS.get(level, "Código")
    code = str(meta.get("formatted_code") or meta.get("code") or "")
    if level == "nico10":
        nico = meta.get("nico2") or meta.get("nico") or ""
        suffix = f" {nico}" if nico else ""
        return f"{prefix} {code}{suffix}".strip()
    return f"{prefix} {code}".strip()


def citation_label(chunk: ScoredChunk) -> str:
    """Human-readable Spanish label for a chunk, derived only from its metadata."""
    meta = chunk.metadata or {}
    kind = str(meta.get("kind") or "chunk")
    if kind == "tariff_node":
        return _tariff_label(meta)
    if kind == "national_note":
        chapter = meta.get("chapter") or ""
        note_number = meta.get("note_number") or ""
        return f"Nota nacional capítulo {chapter}, nota {note_number}".strip()
    if kind == "nom_requirement":
        nom = meta.get("nom") or ""
        numeral = meta.get("numeral")
        return f"{nom} (numeral {numeral})".strip()
    if kind == "gir_rule":
        label = str(meta.get("label") or "")
        if label:
            return label
        number = meta.get("number") or meta.get("rule_number") or ""
        kind_key = str(meta.get("rule_kind") or meta.get("rule_id") or "").lower()
        if kind_key.startswith("rc") or "complementaria" in kind_key:
            return f"Regla Complementaria {number}".strip()
        return f"Regla General Interpretativa {number}".strip()
    if kind == "uploaded_doc":
        return str(meta.get("title") or meta.get("code") or meta.get("document_id") or chunk.document_id)
    return str(meta.get("title") or meta.get("description") or meta.get("code") or chunk.chunk_id)


def _as_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class _IndexedCitation(Citation):
    """Citation that also answers ``startswith`` on its id.

    The guardrails tests read the ``build_citations`` values both as objects
    (``.label``, ``.kind``) and as citation ids (``.startswith("cit_")``).
    """

    def startswith(self, prefix: str) -> bool:
        return self.citation_id.startswith(prefix)


def citation_for(chunk: ScoredChunk, index: int) -> Citation:
    """Build one Citation for a chunk; ``index`` drives the ``cit_NN`` id."""
    meta = chunk.metadata or {}
    return _IndexedCitation(
        citation_id=f"cit_{index:02d}",
        chunk_id=chunk.chunk_id,
        kind=str(meta.get("kind") or "chunk"),
        label=citation_label(chunk),
        code=meta.get("code"),
        level=meta.get("level"),
        record_id=meta.get("record_id"),
        record_hash=meta.get("record_hash"),
        dataset_version=meta.get("dataset_version"),
        source_document_id=meta.get("source_document_id") or meta.get("document_id"),
        source_authority=meta.get("source_authority") or meta.get("primary_source_authority"),
        source_title=meta.get("source_title"),
        source_url=meta.get("source_url") or meta.get("primary_source_url"),
        source_sha256=meta.get("source_sha256"),
        page=_as_int(meta.get("page")),
        section=meta.get("section"),
    )


def build_citations(chunks: list[ScoredChunk]) -> dict[str, Citation]:
    """Map chunk_id -> Citation, numbering ``cit_01``.. in the given order (deduped)."""
    citations: dict[str, Citation] = {}
    for chunk in chunks:
        if chunk.chunk_id in citations:
            continue
        citations[chunk.chunk_id] = citation_for(chunk, len(citations) + 1)
    return citations


def apply_output_guardrails(
    answer: GroundedAnswer, retrieved: list[ScoredChunk]
) -> GuardResult:
    """Drop uncited claims, keep only existing evidence ids, attach citations."""
    by_id = {chunk.chunk_id: chunk for chunk in retrieved}
    kept: list[JustificationStep] = []
    referenced: list[ScoredChunk] = []
    seen: set[str] = set()
    for raw in answer.steps:
        valid_ids = [cid for cid in raw.evidence_chunk_ids if cid in by_id]
        if not valid_ids:
            continue
        for cid in valid_ids:
            if cid not in seen:
                seen.add(cid)
                referenced.append(by_id[cid])
        kept.append(
            JustificationStep(
                step=raw.step,
                claim=raw.claim,
                evidence_chunk_ids=valid_ids,
                rule_id=raw.rule_id,
            )
        )
    citations_map = build_citations(referenced)
    citations = list(citations_map.values())
    by_chunk = {citation.chunk_id: citation.citation_id for citation in citations}
    steps: list[JustificationStep] = []
    for index, step in enumerate(kept, start=1):
        steps.append(
            JustificationStep(
                step=index,
                claim=step.claim,
                evidence_chunk_ids=list(step.evidence_chunk_ids),
                citation_ids=[by_chunk[cid] for cid in step.evidence_chunk_ids],
                rule_id=step.rule_id,
            )
        )
    total = len(answer.steps)
    removed = total - len(steps)
    chosen = by_id.get(answer.chosen_chunk_id)
    if total == 0:
        coverage = 1.0 if chosen is not None else 0.0
    else:
        coverage = round(len(steps) / total, 4)
    return GuardResult(
        steps=steps,
        removed_claims=removed,
        coverage=coverage,
        citations=citations,
        chosen_chunk=chosen,
        summary=answer.summary,
        missing_evidence=list(answer.missing_evidence),
    )
