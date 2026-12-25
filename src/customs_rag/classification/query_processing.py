"""Query processing: normalization, length guard, scope gate, reformulation (plan 4.6/4.14)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pydantic import ValidationError

from customs_rag.classification.ports import GateDecision
from customs_rag.classification.schemas import (
    ExtractedQuery,
    QueryInfo,
    ReformulationExtracted,
    ReformulationResult,
)
from customs_rag.classification.scope_gate import content_tokens, has_rate_intent
from customs_rag.shared.exceptions import LLMUnavailableError, OutOfScopeError, QueryTooShortError
from customs_rag.shared.prompt_loader import render
from customs_rag.shared.text import normalize_query, visible_length

if TYPE_CHECKING:
    from customs_rag.classification.ports import LLMClient
    from customs_rag.classification.scope_gate import ScopeGate
    from customs_rag.shared.config import Settings

HINTED_CODE_RE = re.compile(r"\b\d{4}\.\d{2}\.\d{2}\b")
FALLBACK_CONFIDENCE_CAP = 0.5
REFORMULATION_PROMPT_VERSION = "reformulate-v1"


@dataclass
class QueryProcessingResult:
    normalized: str
    visible_len: int
    gate: GateDecision
    query_info: QueryInfo
    rate_question: bool
    hinted_codes: list[str]


def extract_hinted_codes(query: str) -> list[str]:
    """Tariff codes written like ``0402.10.01`` as digit strings."""
    return [match.replace(".", "") for match in HINTED_CODE_RE.findall(query)]


def _fallback_query_info(normalized: str, terms: list[str], rate_question: bool) -> QueryInfo:
    return QueryInfo(
        text=normalized,
        normalized_terms=terms,
        reformulated=normalized,
        reformulation_model=None,
        variants=[],
        extracted=ExtractedQuery(
            product_terms=terms,
            hinted_codes=extract_hinted_codes(normalized),
            rate_question=rate_question,
        ),
        source="fallback",
        confidence=FALLBACK_CONFIDENCE_CAP,
    )


def _to_extracted(raw: ReformulationExtracted, terms: list[str], query: str) -> ExtractedQuery:
    hinted = list(raw.hinted_codes) or extract_hinted_codes(query)
    return ExtractedQuery(
        product_terms=list(raw.product_terms) or terms,
        material=raw.material,
        use=raw.use,
        presentation=raw.presentation,
        brand_or_model=raw.brand_or_model,
        origin_country=raw.origin_country,
        destination_regime=raw.destination_regime,
        hinted_codes=hinted,
        rate_question=raw.rate_question,
        missing_facets=list(raw.missing_facets),
    )


def reformulate_query(
    normalized: str,
    *,
    llm: LLMClient,
    settings: Settings,
    rate_question: bool,
) -> QueryInfo:
    """Call the reformulator; on LLM failure or bad output fall back to the cleaned text."""
    terms = content_tokens(normalized)
    system = render("query_reformulation", "v1", "system")
    user = render(
        "query_reformulation",
        "v1",
        "user",
        query=normalized,
        normalized_terms=terms,
        rate_question=rate_question,
    )
    try:
        result = llm.call_structured(
            system=system,
            user=user,
            schema=ReformulationResult.model_json_schema(),
            schema_name="query_reformulation",
            # The reformulation JSON (search_query + up to 3 variants + extracted
            # fields) ran to ~550 tokens and was cut at 512 (finish_reason=length,
            # invalid JSON -> silent fallback). 1024 leaves headroom.
            max_tokens=min(1024, settings.LLM_MAX_OUTPUT_TOKENS),
            temperature=0.0,
            timeout=settings.LLM_TIMEOUT_SECONDS,
        )
        reformulation = ReformulationResult.model_validate(result.content)
    except (LLMUnavailableError, ValidationError):
        return _fallback_query_info(normalized, terms, rate_question)
    extracted = _to_extracted(reformulation.extracted, terms, normalized)
    return QueryInfo(
        text=normalized,
        normalized_terms=terms,
        reformulated=reformulation.search_query,
        reformulation_model=result.model or "fake-llm",
        variants=list(reformulation.variants),
        extracted=extracted,
        source="llm",
        confidence=reformulation.confidence,
    )


def process_query(
    query: str,
    *,
    llm: LLMClient,
    scope_gate: ScopeGate,
    settings: Settings,
    lexicon: frozenset[str],
) -> QueryProcessingResult:
    """Normalize, enforce length, run the scope gate, detect rate intent, reformulate."""
    normalized = normalize_query(query)
    length = visible_length(normalized)
    if length < settings.MIN_QUERY_CHARS:
        raise QueryTooShortError(min_chars=settings.MIN_QUERY_CHARS)
    gate = scope_gate.evaluate(normalized, lexicon)
    if not gate.in_scope:
        raise OutOfScopeError(gate.reason_code)
    rate_question = has_rate_intent(normalized)
    hinted_codes = extract_hinted_codes(normalized)
    query_info = reformulate_query(
        normalized, llm=llm, settings=settings, rate_question=rate_question
    )
    return QueryProcessingResult(
        normalized=normalized,
        visible_len=length,
        gate=gate,
        query_info=query_info,
        rate_question=rate_question,
        hinted_codes=hinted_codes,
    )
