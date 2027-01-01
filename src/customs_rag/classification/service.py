"""ClassificationService: input guard, scope gate, retrieval, generation, confidence."""

from __future__ import annotations

import hashlib
from collections import OrderedDict
from collections.abc import Callable
from time import perf_counter
from typing import Any

from pydantic import ValidationError

from customs_rag.classification.confidence import compute_confidence
from customs_rag.classification.guardrails import GuardResult, apply_output_guardrails
from customs_rag.classification.ports import LLMResult, TraceSink
from customs_rag.classification.query_processing import (
    extract_hinted_codes,
    reformulate_query,
)
from customs_rag.classification.schemas import (
    Candidate,
    Citation,
    ClassificationRequest,
    ClassificationResponse,
    GenerationInfo,
    GirRuleRef,
    GroundedAnswer,
    GroundedStep,
    Guardrails,
    Justification,
    MissingEvidence,
    NationalNoteRef,
    NomRequirement,
    PathStep,
    QueryInfo,
    RatesInfo,
    RateValue,
    RelatedRequirements,
    ResultInfo,
    ReviewInfo,
    TraceInfo,
)
from customs_rag.classification.scope_gate import ScopeGate, has_rate_intent
from customs_rag.retrieval.ports import ScoredChunk
from customs_rag.shared.exceptions import OutOfScopeError, QueryTooShortError
from customs_rag.shared.prompt_loader import render
from customs_rag.shared.text import normalize_query, visible_length

_FALLBACK_CLAIM = "Sugerencia basada en la evidencia recuperada."
_RATE_KEYS = (
    "igi_text", "igi_kind", "igi_value", "ige_text", "ige_kind", "ige_value",
    "unit_name", "unit", "rate_effective_from", "rate_effective_to", "validity_basis",
)


def _float_or_none(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int_or_none(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _clamp01(value: float | None) -> float:
    """Clamp a similarity score to [0, 1]; None becomes 0.0."""
    if value is None:
        return 0.0
    return max(0.0, min(1.0, float(value)))


def _rates_from(meta: dict[str, Any]) -> RatesInfo | None:
    if not any(key in meta for key in _RATE_KEYS):
        return None
    return RatesInfo(
        igi=RateValue(
            text=meta.get("igi_text"),
            kind=meta.get("igi_kind"),
            value=_float_or_none(meta.get("igi_value")),
        ),
        ige=RateValue(
            text=meta.get("ige_text"),
            kind=meta.get("ige_kind"),
            value=_float_or_none(meta.get("ige_value")),
        ),
        unit=meta.get("unit_name") or meta.get("unit"),
        rate_effective_from=meta.get("rate_effective_from"),
        rate_effective_to=meta.get("rate_effective_to"),
        validity_basis=meta.get("validity_basis"),
    )


def _path_from(meta: dict[str, Any], level: str, code: str, description: str) -> list[PathStep]:
    steps: list[PathStep] = []
    for entry in meta.get("parent_path") or []:
        if not isinstance(entry, dict):
            continue
        steps.append(
            PathStep(
                level=str(entry.get("level") or ""),
                code=str(entry.get("code") or ""),
                description=str(entry.get("description") or ""),
            )
        )
    steps.append(PathStep(level=level, code=code, description=description))
    return steps


def _result_from(chunk: ScoredChunk) -> ResultInfo:
    meta = chunk.metadata or {}
    code = str(meta.get("code") or chunk.chunk_id)
    level = str(meta.get("level") or "")
    description = str(meta.get("description") or meta.get("name") or chunk.text or "")
    return ResultInfo(
        code=code,
        formatted_code=str(meta.get("formatted_code") or code),
        level=level,
        description=description,
        name=description,
        path=_path_from(meta, level, code, description),
        rates=_rates_from(meta),
        dataset_version=meta.get("dataset_version"),
        ligie_version=meta.get("ligie_version"),
    )


def _fallback_answer(chunks: list[ScoredChunk]) -> GroundedAnswer:
    first = chunks[0].chunk_id
    return GroundedAnswer(
        summary=_FALLBACK_CLAIM,
        steps=[
            GroundedStep(
                step=1,
                claim=_FALLBACK_CLAIM,
                evidence_chunk_ids=[first],
                rule_id=None,
            )
        ],
        chosen_chunk_id=first,
        missing_evidence=[],
    )


def _citations_by_chunk(citations: list[Citation]) -> dict[str, str]:
    return {citation.chunk_id: citation.citation_id for citation in citations}


def _chosen_candidate(
    chosen: ScoredChunk | None, candidates: list[Candidate]
) -> Candidate | None:
    """The ranked Candidate for the chosen chunk, or one built from its metadata (spec 025)."""
    if chosen is None:
        return None
    for candidate in candidates:
        if candidate.chunk_id == chosen.chunk_id:
            return candidate
    meta = chosen.metadata or {}
    return Candidate(
        rank=0,
        code=meta.get("code"),
        formatted_code=meta.get("formatted_code"),
        chunk_id=chosen.chunk_id,
        score=round(float(chosen.score), 4),
        rerank_score=(
            round(float(chosen.rerank_score), 4) if chosen.rerank_score is not None else None
        ),
        reason=meta.get("description") or None,
    )


def _merge_evidence(
    retrieved: list[ScoredChunk], extra: list[ScoredChunk]
) -> list[ScoredChunk]:
    """Retrieved chunks plus tool-returned evidence, deduplicated in order (spec 023)."""
    seen = {chunk.chunk_id for chunk in retrieved}
    merged = list(retrieved)
    for chunk in extra:
        if chunk.chunk_id not in seen:
            seen.add(chunk.chunk_id)
            merged.append(chunk)
    return merged


def review_for(request_id: str) -> ReviewInfo:
    """Review info bound to the current request id (cache hits and misses alike)."""
    return ReviewInfo(required=True, state="pending", endpoint=f"POST /v1/reviews/{request_id}")


def _related(
    chunks: list[ScoredChunk], citation_ids: dict[str, str], result_code: str | None
) -> RelatedRequirements:
    noms: list[NomRequirement] = []
    notes: list[NationalNoteRef] = []
    rules: list[GirRuleRef] = []
    for chunk in chunks:
        meta = chunk.metadata or {}
        kind = str(meta.get("kind") or "")
        citation_id = citation_ids.get(chunk.chunk_id)
        if kind == "nom_requirement":
            nom_code = str(meta.get("fraction8") or meta.get("code") or "")
            if result_code is None or not nom_code or not str(result_code).startswith(nom_code):
                continue
            noms.append(
                NomRequirement(
                    nom=str(meta.get("nom") or ""),
                    numeral=_int_or_none(meta.get("numeral")),
                    numeral_meaning=meta.get("numeral_meaning"),
                    scope=meta.get("scope"),
                    annex_page=_int_or_none(meta.get("annex_page")),
                    citation_id=citation_id,
                )
            )
        elif kind == "national_note":
            notes.append(
                NationalNoteRef(
                    chapter=str(meta.get("chapter") or ""),
                    note_number=str(meta.get("note_number") or ""),
                    citation_id=citation_id,
                )
            )
        elif kind == "gir_rule":
            label = str(meta.get("label") or "")
            rules.append(
                GirRuleRef(
                    rule_id=str(meta.get("rule_id") or label),
                    label=label or str(meta.get("rule_id") or ""),
                    citation_id=citation_id,
                )
            )
    return RelatedRequirements(noms=noms, national_notes=notes, gir_rules=rules)


class ClassificationService:
    """End-to-end classification pipeline with idempotency and trace events."""

    def __init__(
        self,
        retrieval: Any,
        llm: Any,
        settings: Any,
        *,
        lexicon_provider: Callable[[], frozenset[str]],
        trace_sink: TraceSink | None = None,
        cache: Any = None,
        usage_ledger: Any = None,
        agent: Any = None,
    ) -> None:
        self.retrieval = retrieval
        self.llm = llm
        self.settings = settings
        self.lexicon_provider = lexicon_provider
        self.trace_sink = trace_sink
        self.cache = cache
        self.usage_ledger = usage_ledger
        self.agent = agent
        self.scope_gate = ScopeGate(llm, settings, usage_ledger=usage_ledger)
        self._idempotency: OrderedDict[str, ClassificationResponse] = OrderedDict()

    # --- helpers -----------------------------------------------------------
    def _trace(self, trace_id: str, request_id: str, stage: str, data: dict[str, Any]) -> None:
        if self.trace_sink is not None:
            self.trace_sink.record(trace_id, request_id, stage, data)

    def _lexicon(self) -> frozenset[str]:
        try:
            return frozenset(self.lexicon_provider() or ())
        except Exception:  # noqa: BLE001 - a missing lexicon only weakens grounding
            return frozenset()

    def _remember(self, key: str, response: ClassificationResponse) -> None:
        self._idempotency[key] = response.model_copy(deep=True)
        self._idempotency.move_to_end(key)
        while len(self._idempotency) > self.settings.IDEMPOTENCY_CACHE_SIZE:
            self._idempotency.popitem(last=False)

    # --- public API --------------------------------------------------------
    def classify(
        self, req: ClassificationRequest, *, request_id: str, trace_id: str
    ) -> ClassificationResponse:
        started = perf_counter()
        settings = self.settings
        normalized = normalize_query(req.query)
        length = visible_length(normalized)
        if length < settings.MIN_QUERY_CHARS:
            raise QueryTooShortError(min_chars=settings.MIN_QUERY_CHARS)

        idem_key: str | None = None
        if req.idempotency_key:
            digest = hashlib.sha256(
                (req.idempotency_key + "\x00" + normalized).encode("utf-8")
            ).hexdigest()
            idem_key = digest
            stored = self._idempotency.get(digest)
            if stored is not None:
                self._idempotency.move_to_end(digest)
                return stored.model_copy(deep=True)

        query_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        stages_ms: dict[str, float] = {}

        scope_started = perf_counter()
        gate = self.scope_gate.evaluate(normalized, self._lexicon())
        stages_ms["scope_gate"] = (perf_counter() - scope_started) * 1000.0
        self._trace(
            trace_id,
            request_id,
            "scope_gate",
            {
                "decision": "in_scope" if gate.in_scope else "out_of_scope",
                "reason_code": gate.reason_code,
                "via": gate.via,
                "llm_calls": gate.llm_calls,
                "chars": length,
                "query_hash": query_hash,
            },
        )
        if not gate.in_scope:
            raise OutOfScopeError(gate.reason_code)

        cache_bucket: str | None = None
        if self.cache is not None:
            from customs_rag.classification.cache import bucket_for

            cache_bucket = bucket_for(settings, req.rate_filter)
            hit = self.cache.lookup(cache_bucket, normalized)
            if hit is not None:
                self._trace(
                    trace_id,
                    request_id,
                    "cache",
                    {"hit": True, "kind": hit.kind, "similarity": hit.similarity},
                )
                if self.usage_ledger is not None:
                    self.usage_ledger.record("classification", cache_hit=True)
                cached_response = hit.response.model_copy(deep=True)
                cached_response.request_id = request_id
                cached_response.trace_id = trace_id
                cached_response.review = review_for(request_id)
                cached_response.generation = cached_response.generation.model_copy(
                    update={"cache_hit": "hit"}
                )
                if idem_key:
                    self._remember(idem_key, cached_response)
                return cached_response
            self._trace(trace_id, request_id, "cache", {"hit": False})

        rate_question = has_rate_intent(normalized)
        hinted_codes = extract_hinted_codes(normalized)
        reform_started = perf_counter()
        query_info: QueryInfo = reformulate_query(
            normalized, llm=self.llm, settings=settings, rate_question=rate_question
        )
        stages_ms["reformulate"] = (perf_counter() - reform_started) * 1000.0
        self._trace(
            trace_id,
            request_id,
            "reformulate",
            {
                "source": query_info.source,
                "confidence": query_info.confidence,
                "variants": len(query_info.variants),
                "hinted_codes": len(hinted_codes),
                "latency_ms": round(stages_ms["reformulate"], 2),
            },
        )

        search_query = query_info.reformulated or normalized
        retrieval_result = self.retrieval.search(
            search_query,
            variants=query_info.variants or None,
            rate_filter=req.rate_filter,
        )
        stages_ms.update(retrieval_result.stages_ms or {})
        chunks: list[ScoredChunk] = list(retrieval_result.candidates)
        self._trace(
            trace_id,
            request_id,
            "retrieve",
            {
                "candidates": len(chunks),
                "used_rate_filter": bool(retrieval_result.used_rate_filter),
                "latency_ms": round(float(retrieval_result.stages_ms.get("retrieve", 0.0)), 2),
            },
        )
        if "rerank" in (retrieval_result.stages_ms or {}):
            self._trace(
                trace_id,
                request_id,
                "rerank",
                {
                    "candidates": len(chunks),
                    "latency_ms": round(float(retrieval_result.stages_ms["rerank"]), 2),
                },
            )

        candidates = [
            Candidate(
                rank=index + 1,
                code=(chunk.metadata or {}).get("code"),
                formatted_code=(chunk.metadata or {}).get("formatted_code"),
                chunk_id=chunk.chunk_id,
                score=round(float(chunk.score), 4),
                rerank_score=(
                    round(float(chunk.rerank_score), 4)
                    if chunk.rerank_score is not None else None
                ),
                reason=(chunk.metadata or {}).get("description") or None,
            )
            for index, chunk in enumerate(chunks)
        ]
        review = review_for(request_id)

        if not chunks:
            confidence = compute_confidence(
                retrieval_similarity=0.0,
                rerank_score=0.0,
                candidate_agreement=0.0,
                evidence_coverage=0.0,
                threshold=settings.ABSTENTION_THRESHOLD,
                abstained=True,
            )
            self._trace(trace_id, request_id, "guard", {"kept": 0, "removed": 0, "coverage": 0.0})
            response = ClassificationResponse(
                request_id=request_id,
                trace_id=trace_id,
                status="no_evidence",
                abstained=True,
                query=query_info,
                result=None,
                candidates=[],
                justification=Justification(summary=_FALLBACK_CLAIM, steps=[]),
                citations=[],
                confidence=confidence,
                missing_evidence=[
                    MissingEvidence(
                        kind="no_evidence",
                        detail=(
                            "No se recuperó evidencia del corpus para esta consulta. "
                            "Reintenta describiendo el producto con más detalle."
                        ),
                    )
                ],
                guardrails=Guardrails(
                    input="pass", retrieval="empty", output="pass", citation_coverage=0.0
                ),
                review=review,
                generation=GenerationInfo(
                    model=query_info.reformulation_model,
                    fallback_used=False,
                    prompt_version=settings.PROMPT_VERSION,
                    tokens_in=0,
                    tokens_out=0,
                    cost_usd=0.0,
                    cache_hit="miss",
                ),
                trace=TraceInfo(
                    latency_ms=int(round((perf_counter() - started) * 1000.0)),
                    stages_ms=stages_ms,
                    retrieved_chunk_ids=[],
                ),
            )
            if idem_key:
                self._remember(idem_key, response)
            if self.usage_ledger is not None:
                self.usage_ledger.record("classification", cache_hit=False)
            return response

        # --- grounded generation ------------------------------------------
        context = [
            {
                "chunk_id": chunk.chunk_id,
                "kind": (chunk.metadata or {}).get("kind") or "chunk",
                "level": (chunk.metadata or {}).get("level"),
                "code": (chunk.metadata or {}).get("code"),
                "text": chunk.text,
            }
            for chunk in chunks
        ]
        system = render("classification", "v1", "system")
        user = render(
            "classification", "v1", "user", query=normalized, search_query=search_query,
            chunks=context,
        )
        agent_outcome: Any = None
        evidence: list[ScoredChunk] = chunks
        llm_result: LLMResult
        if settings.AGENT_ENABLED and self.agent is not None:
            agent_started = perf_counter()
            agent_outcome = self.agent.run(
                query=normalized,
                search_query=search_query,
                chunks=chunks,
                request_id=request_id,
                trace_id=trace_id,
            )
            stages_ms["agent"] = (perf_counter() - agent_started) * 1000.0
            if agent_outcome.stop_reason != "completed" or agent_outcome.answer is None:
                agent_outcome = None  # fall back to the deterministic generation below
        if agent_outcome is not None:
            answer = agent_outcome.answer
            evidence = _merge_evidence(chunks, agent_outcome.evidence)
            llm_result = LLMResult(
                content={},
                model=agent_outcome.model or "fake-llm",
                tokens_in=agent_outcome.tokens_in,
                tokens_out=agent_outcome.tokens_out,
                cost_usd=agent_outcome.cost_usd,
                fallback_used=agent_outcome.fallback_used,
                latency_ms=agent_outcome.latency_ms,
            )
            stages_ms["generate"] = round(agent_outcome.latency_ms, 2)
        else:
            generate_started = perf_counter()
            llm_result = self.llm.call_structured(
                system=system,
                user=user,
                schema=GroundedAnswer.model_json_schema(),
                schema_name="classification",
                max_tokens=settings.LLM_MAX_OUTPUT_TOKENS,
                temperature=0.0,
                timeout=settings.LLM_TIMEOUT_SECONDS,
            )
            try:
                answer = GroundedAnswer.model_validate(llm_result.content)
            except ValidationError:
                answer = _fallback_answer(chunks)
            stages_ms["generate"] = (perf_counter() - generate_started) * 1000.0

        guard_started = perf_counter()
        guard: GuardResult = apply_output_guardrails(answer, evidence)
        stages_ms["guard"] = (perf_counter() - guard_started) * 1000.0
        self._trace(
            trace_id,
            request_id,
            "guard",
            {
                "kept": len(guard.steps),
                "removed": guard.removed_claims,
                "coverage": guard.coverage,
                "citations": len(guard.citations),
            },
        )
        if agent_outcome is None:
            self._trace(
                trace_id,
                request_id,
                "generate",
                {
                    "model": llm_result.model,
                    "fallback_used": llm_result.fallback_used,
                    "tokens_in": llm_result.tokens_in,
                    "tokens_out": llm_result.tokens_out,
                    "latency_ms": round(stages_ms["generate"], 2),
                },
            )

        with_vector = [
            _clamp01(chunk.vector_score) for chunk in chunks if chunk.vector_score is not None
        ]
        if not with_vector:
            with_vector = [_clamp01(chunk.score) for chunk in chunks]
        # The evidence signal is the similarity of the best candidate: averaging
        # over all top-k candidates mixes in low-similarity noise and drags a
        # confident hit below the abstention threshold (observed on the real
        # corpus: top-1 cosine 0.60, top-k mean 0.45 -> abstained).
        retrieval_similarity = max(with_vector) if with_vector else 0.0
        top_rerank = next(
            (c.rerank_score for c in chunks if c.rerank_score is not None), None
        )
        rerank_score = (
            _clamp01(top_rerank) if top_rerank is not None else retrieval_similarity
        )
        ordered = sorted(with_vector, reverse=True)
        top_vector = ordered[0] if ordered else 0.0
        if len(ordered) >= 2 and top_vector > 0:
            candidate_agreement = max(0.0, min(1.0, 1.0 - (top_vector - ordered[1]) / top_vector))
        else:
            candidate_agreement = 0.5
        threshold = settings.ABSTENTION_THRESHOLD
        confidence = compute_confidence(
            retrieval_similarity=float(retrieval_similarity),
            rerank_score=float(rerank_score),
            candidate_agreement=float(candidate_agreement),
            evidence_coverage=guard.coverage,
            threshold=threshold,
        )
        abstained = confidence.score < threshold or guard.chosen_chunk is None
        if abstained:
            confidence = compute_confidence(
                retrieval_similarity=float(retrieval_similarity),
                rerank_score=float(rerank_score),
                candidate_agreement=float(candidate_agreement),
                evidence_coverage=guard.coverage,
                threshold=threshold,
                abstained=True,
            )

        result: ResultInfo | None = None
        if not abstained and guard.chosen_chunk is not None:
            result = _result_from(guard.chosen_chunk)
        citation_ids = _citations_by_chunk(guard.citations)
        guardrails = Guardrails(
            input="pass",
            retrieval="pass",
            output="repaired" if guard.removed_claims else "pass",
            citation_coverage=guard.coverage,
            unsupported_claims_removed=guard.removed_claims,
        )
        response = ClassificationResponse(
            request_id=request_id,
            trace_id=trace_id,
            status="abstained" if abstained else "answered",
            abstained=abstained,
            query=query_info,
            result=result,
            candidates=candidates,
            chosen_candidate=_chosen_candidate(guard.chosen_chunk, candidates),
            justification=Justification(summary=guard.summary, steps=guard.steps),
            citations=guard.citations,
            confidence=confidence,
            missing_evidence=guard.missing_evidence,
            related_requirements=_related(
                evidence, citation_ids, result.code if result is not None else None
            ),
            guardrails=guardrails,
            review=review,
            generation=GenerationInfo(
                model=llm_result.model or "fake-llm",
                fallback_used=llm_result.fallback_used,
                prompt_version=settings.PROMPT_VERSION,
                tokens_in=llm_result.tokens_in,
                tokens_out=llm_result.tokens_out,
                cost_usd=llm_result.cost_usd,
                cache_hit="miss",
            ),
            trace=TraceInfo(
                latency_ms=int(round((perf_counter() - started) * 1000.0)),
                stages_ms=stages_ms,
                retrieved_chunk_ids=[chunk.chunk_id for chunk in evidence],
            ),
        )
        if idem_key:
            self._remember(idem_key, response)
        if self.usage_ledger is not None:
            self.usage_ledger.record(
                "classification",
                model=llm_result.model or "fake-llm",
                tokens_in=llm_result.tokens_in,
                tokens_out=llm_result.tokens_out,
                cost_usd=llm_result.cost_usd,
                cache_hit=False,
            )
        if self.cache is not None and cache_bucket is not None:
            self.cache.store(cache_bucket, normalized, response)
        return response
