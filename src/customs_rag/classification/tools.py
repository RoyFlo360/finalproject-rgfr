"""Read-only agent tools over the existing corpus and retrieval ports (spec 023).

The agent may only call the fixed allow-list in ``TOOL_SPECS``. Every tool takes
a typed argument model (``extra="forbid"``) with a required closed-enum ``why``
field — the short justification logged in the trace. Tool results are data: they
return ``ScoredChunk`` evidence items (unscored) whose text is capped by
``AGENT_TOOL_RESULT_MAX_CHARS``. A tool failure becomes an error outcome and
never raises through the request.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from time import perf_counter
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from customs_rag.retrieval.ports import ScoredChunk

if TYPE_CHECKING:
    from customs_rag.shared.config import Settings

__all__ = [
    "WHY_CODES",
    "ToolOutcome",
    "ToolRegistry",
    "TOOL_NAMES",
]

WhyCode = Literal[
    "search",
    "compare_candidates",
    "lookup_rates",
    "lookup_nom",
    "lookup_notes",
    "lookup_path",
    "lookup_chunk",
]

WHY_CODES: tuple[str, ...] = (
    "search",
    "compare_candidates",
    "lookup_rates",
    "lookup_nom",
    "lookup_notes",
    "lookup_path",
    "lookup_chunk",
)


def _normalize_code(value: str) -> str:
    digits = str(value).strip().replace(".", "")
    if not digits.isdigit() or not 2 <= len(digits) <= 10:
        raise ValueError("code must be 2 to 10 digits (dots allowed)")
    return digits


def _normalize_chapter(value: str) -> str:
    digits = str(value).strip()
    if not digits.isdigit() or not 1 <= len(digits) <= 2:
        raise ValueError("chapter must be 1 or 2 digits")
    return digits.zfill(2)


class _ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    why: WhyCode


class SearchCorpusArgs(_ToolArgs):
    query: str = Field(min_length=1, max_length=500)


class GetChunkArgs(_ToolArgs):
    chunk_id: str = Field(min_length=1, max_length=200)


class CodeArgs(_ToolArgs):
    code: str = Field(min_length=2, max_length=14)

    @field_validator("code")
    @classmethod
    def _code(cls, value: str) -> str:
        return _normalize_code(value)


class ChapterArgs(_ToolArgs):
    chapter: str = Field(min_length=1, max_length=4)

    @field_validator("chapter")
    @classmethod
    def _chapter(cls, value: str) -> str:
        return _normalize_chapter(value)


@dataclass
class ToolOutcome:
    """One tool execution outcome; evidence items are unscored and citable."""

    name: str
    why: str = "invalid"
    status: str = "ok"  # ok | error
    results: int = 0
    evidence: list[ScoredChunk] = field(default_factory=list)
    message: str = ""
    error_type: str | None = None
    args: int = 0
    arg_hash: str = ""
    latency_ms: float = 0.0


@dataclass(frozen=True)
class _ToolSpec:
    name: str
    description: str
    args_model: type[_ToolArgs]
    handler: str


TOOL_SPECS: tuple[_ToolSpec, ...] = (
    _ToolSpec(
        name="search_corpus",
        description="Busca fragmentos del corpus arancelario (búsqueda híbrida) y devuelve evidencia.",
        args_model=SearchCorpusArgs,
        handler="_search_corpus",
    ),
    _ToolSpec(
        name="get_chunk",
        description="Lee un fragmento del corpus por su chunk_id.",
        args_model=GetChunkArgs,
        handler="_get_chunk",
    ),
    _ToolSpec(
        name="get_hierarchy_path",
        description="Devuelve la ruta jerárquica (capítulo, partida, subpartida, fracción, NICO) de un código.",
        args_model=CodeArgs,
        handler="_get_hierarchy_path",
    ),
    _ToolSpec(
        name="get_rates",
        description="Devuelve los impuestos IGI/IGE del código desde los metadatos del chunk (no se calculan).",
        args_model=CodeArgs,
        handler="_get_rates",
    ),
    _ToolSpec(
        name="get_nom_requirements",
        description="Devuelve los requisitos NOM de una fracción (8 dígitos).",
        args_model=CodeArgs,
        handler="_get_nom_requirements",
    ),
    _ToolSpec(
        name="get_national_notes",
        description="Devuelve las notas nacionales de un capítulo (2 dígitos).",
        args_model=ChapterArgs,
        handler="_get_national_notes",
    ),
)

TOOL_NAMES: tuple[str, ...] = tuple(spec.name for spec in TOOL_SPECS)
_SPECS_BY_NAME: dict[str, _ToolSpec] = {spec.name: spec for spec in TOOL_SPECS}


def _slug(name: str) -> str:
    """Safe stage-name token for an unknown tool name (alnum and underscore only)."""
    cleaned = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in str(name))
    return cleaned[:40] or "unknown"


def _arg_hash(raw: dict[str, Any]) -> str:
    payload = json.dumps(raw, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ToolRegistry:
    """Allow-listed read-only tools over RetrievalService and CorpusReader."""

    def __init__(self, retrieval: Any, reader: Any, settings: Settings) -> None:
        self.retrieval = retrieval
        self.reader = reader
        self.settings = settings

    # --- OpenAI-style tool schemas ----------------------------------------
    def schemas(self) -> list[dict[str, Any]]:
        """The tool definitions passed to the model (allow-list only)."""
        return [
            {
                "type": "function",
                "function": {
                    "name": spec.name,
                    "description": spec.description,
                    "parameters": spec.args_model.model_json_schema(),
                },
            }
            for spec in TOOL_SPECS
        ]

    # --- dispatch ----------------------------------------------------------
    def execute(self, name: str, arguments: Any) -> ToolOutcome:
        """Validate arguments and dispatch one tool call; never raises."""
        started = perf_counter()
        raw = arguments if isinstance(arguments, dict) else {}
        args_count = len(raw)
        digest = _arg_hash(raw)
        raw_why = raw.get("why")
        why = str(raw_why) if raw_why in WHY_CODES else "invalid"
        spec = _SPECS_BY_NAME.get(name)
        if spec is None:
            return ToolOutcome(
                name=_slug(name),
                why=why,
                status="error",
                error_type="UnknownTool",
                args=args_count,
                arg_hash=digest,
                latency_ms=(perf_counter() - started) * 1000.0,
            )
        try:
            for value in raw.values():
                if isinstance(value, str) and len(value) > self.settings.AGENT_MAX_ARGUMENT_CHARS:
                    raise ValueError("argument too long")
            parsed = spec.args_model.model_validate(raw)
            outcome = getattr(self, spec.handler)(parsed)
        except (ValidationError, ValueError) as exc:
            error_type = "ValidationError" if isinstance(exc, ValidationError) else "ValueError"
            return ToolOutcome(
                name=spec.name,
                why=why,
                status="error",
                error_type=error_type,
                args=args_count,
                arg_hash=digest,
                latency_ms=(perf_counter() - started) * 1000.0,
            )
        except Exception as exc:  # noqa: BLE001 - a tool failure must never break the request
            return ToolOutcome(
                name=spec.name,
                why=why,
                status="error",
                error_type=type(exc).__name__,
                args=args_count,
                arg_hash=digest,
                latency_ms=(perf_counter() - started) * 1000.0,
            )
        outcome.name = spec.name
        outcome.why = parsed.why
        outcome.args = args_count
        outcome.arg_hash = digest
        outcome.latency_ms = (perf_counter() - started) * 1000.0
        outcome.message = self._render_message(outcome)
        return outcome

    # --- handlers ----------------------------------------------------------
    def _search_corpus(self, args: SearchCorpusArgs) -> ToolOutcome:
        result = self.retrieval.search(args.query, top_k=self.settings.AGENT_TOOL_TOP_K)
        evidence = [
            self._unscored(chunk.chunk_id, chunk.document_id, chunk.text, chunk.metadata)
            for chunk in result.candidates
        ]
        return ToolOutcome(
            name="search_corpus",
            evidence=evidence,
            results=len(evidence),
            message=f"{len(evidence)} resultado(s) de búsqueda para la consulta.",
        )

    def _get_chunk(self, args: GetChunkArgs) -> ToolOutcome:
        row = self.reader.get_chunk(args.chunk_id)
        if row is None:
            return ToolOutcome(name="get_chunk", results=0, message="Sin resultados.")
        evidence = [self._from_row(row)]
        return ToolOutcome(
            name="get_chunk",
            evidence=evidence,
            results=len(evidence),
            message=f"Fragmento {args.chunk_id}.",
        )

    def _get_hierarchy_path(self, args: CodeArgs) -> ToolOutcome:
        row = self.reader.get_chunk(f"chunk_node_{args.code}")
        if row is None:
            return ToolOutcome(name="get_hierarchy_path", results=0, message="Sin resultados.")
        evidence = [self._from_row(row)]
        meta = row.get("metadata") or {}
        lines: list[str] = []
        for entry in meta.get("parent_path") or []:
            if isinstance(entry, dict):
                lines.append(
                    f"{entry.get('level')}: {entry.get('code')} — {entry.get('description')}"
                )
        lines.append(
            f"{meta.get('level')}: {meta.get('code')} — {meta.get('description')}"
        )
        return ToolOutcome(
            name="get_hierarchy_path",
            evidence=evidence,
            results=len(evidence),
            message="Ruta jerárquica:\n" + "\n".join(lines),
        )

    def _get_rates(self, args: CodeArgs) -> ToolOutcome:
        row = self.reader.get_chunk(f"chunk_node_{args.code}")
        if row is None:
            return ToolOutcome(name="get_rates", results=0, message="Sin resultados.")
        evidence = [self._from_row(row)]
        meta = row.get("metadata") or {}
        summary = (
            f"IGI: {meta.get('igi_text') or 'n/d'} ({meta.get('igi_kind') or 'n/d'})"
            f" | IGE: {meta.get('ige_text') or 'n/d'} ({meta.get('ige_kind') or 'n/d'})"
            f" | Unidad: {meta.get('unit_name') or 'n/d'}"
            f" | Vigencia: {meta.get('rate_effective_from') or 'n/d'}"
            f"..{meta.get('rate_effective_to') or 'n/d'}"
            f" | Base: {meta.get('validity_basis') or 'n/d'}"
        )
        return ToolOutcome(
            name="get_rates",
            evidence=evidence,
            results=len(evidence),
            message=summary,
        )

    def _get_nom_requirements(self, args: CodeArgs) -> ToolOutcome:
        rows = self.reader.nom_chunks_for_code(args.code, limit=self.settings.AGENT_TOOL_TOP_K)
        evidence = [self._from_row(row) for row in rows]
        return ToolOutcome(
            name="get_nom_requirements",
            evidence=evidence,
            results=len(evidence),
            message=f"{len(evidence)} requisito(s) NOM para la fracción {args.code}.",
        )

    def _get_national_notes(self, args: ChapterArgs) -> ToolOutcome:
        rows = self.reader.national_note_chunks(
            args.chapter, limit=self.settings.AGENT_TOOL_TOP_K
        )
        evidence = [self._from_row(row) for row in rows]
        return ToolOutcome(
            name="get_national_notes",
            evidence=evidence,
            results=len(evidence),
            message=f"{len(evidence)} nota(s) nacionales para el capítulo {args.chapter}.",
        )

    # --- helpers -----------------------------------------------------------
    def _cap(self, text: str) -> str:
        limit = self.settings.AGENT_TOOL_RESULT_MAX_CHARS
        return text if len(text) <= limit else text[:limit]

    def _unscored(
        self, chunk_id: str, document_id: str, text: str, metadata: dict[str, Any]
    ) -> ScoredChunk:
        return ScoredChunk(
            chunk_id=chunk_id,
            document_id=document_id,
            text=self._cap(text or ""),
            metadata=dict(metadata or {}),
            score=0.0,
            vector_score=None,
            lexical_score=None,
            rerank_score=None,
        )

    def _from_row(self, row: dict[str, Any]) -> ScoredChunk:
        return self._unscored(
            str(row.get("chunk_id") or ""),
            str(row.get("document_id") or ""),
            str(row.get("text") or ""),
            row.get("metadata") or {},
        )

    def _render_message(self, outcome: ToolOutcome) -> str:
        lines: list[str] = []
        if outcome.message:
            lines.append(outcome.message)
        for chunk in outcome.evidence:
            meta = chunk.metadata or {}
            lines.append(
                f"[{chunk.chunk_id}] ({meta.get('kind') or 'chunk'}, "
                f"{meta.get('level') or 'n/a'}, {meta.get('code') or 'n/a'}) {chunk.text}"
            )
        if not lines:
            return "Sin resultados."
        return "\n".join(lines)
