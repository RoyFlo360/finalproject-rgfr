"""Public schemas of the classification module (answer contract, plan §4.11)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Status = Literal["answered", "abstained", "no_evidence"]
Band = Literal["high", "medium", "low", "insufficient"]
Regime = Literal["import", "export", "temporary"]


class RateFilter(BaseModel):
    """Structured rate/validity filter (rate questions bypass semantic search)."""

    model_config = ConfigDict(extra="forbid")

    igi_kind: str | None = None
    ige_kind: str | None = None
    igi_min: float | None = Field(default=None, ge=0, le=100)
    igi_max: float | None = Field(default=None, ge=0, le=100)


class ClassificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=10, max_length=2000)
    idempotency_key: str | None = Field(default=None, max_length=128)
    rate_filter: RateFilter | None = None


class ExtractedQuery(BaseModel):
    product_terms: list[str] = Field(default_factory=list)
    material: str | None = None
    use: str | None = None
    presentation: str | None = None
    brand_or_model: str | None = None
    origin_country: str | None = None
    destination_regime: Regime | None = None
    hinted_codes: list[str] = Field(default_factory=list)
    rate_question: bool = False
    missing_facets: list[str] = Field(default_factory=list)


class QueryInfo(BaseModel):
    text: str
    normalized_terms: list[str] = Field(default_factory=list)
    reformulated: str | None = None
    reformulation_model: str | None = None
    variants: list[str] = Field(default_factory=list)
    extracted: ExtractedQuery | None = None
    source: Literal["llm", "fallback"] = "fallback"
    confidence: float = 0.0


class PathStep(BaseModel):
    level: str
    code: str
    description: str


class RateValue(BaseModel):
    text: str | None = None
    kind: str | None = None
    value: float | None = None


class RatesInfo(BaseModel):
    igi: RateValue | None = None
    ige: RateValue | None = None
    unit: str | None = None
    rate_effective_from: str | None = None
    rate_effective_to: str | None = None
    validity_basis: str | None = None


class ResultInfo(BaseModel):
    code: str
    formatted_code: str
    level: str
    description: str
    name: str | None = None
    path: list[PathStep] = Field(default_factory=list)
    rates: RatesInfo | None = None
    dataset_version: str | None = None
    ligie_version: str | None = None


class Candidate(BaseModel):
    rank: int
    code: str | None = None
    formatted_code: str | None = None
    chunk_id: str | None = None
    score: float = 0.0
    rerank_score: float | None = None
    reason: str | None = None


class JustificationStep(BaseModel):
    step: int
    claim: str
    evidence_chunk_ids: list[str] = Field(default_factory=list)
    citation_ids: list[str] = Field(default_factory=list)
    rule_id: str | None = None


class Justification(BaseModel):
    summary: str
    steps: list[JustificationStep] = Field(default_factory=list)


class Citation(BaseModel):
    citation_id: str
    chunk_id: str
    kind: str
    label: str
    code: str | None = None
    level: str | None = None
    record_id: str | None = None
    record_hash: str | None = None
    dataset_version: str | None = None
    source_document_id: str | None = None
    source_authority: str | None = None
    source_title: str | None = None
    source_url: str | None = None
    source_sha256: str | None = None
    page: int | None = None
    section: str | None = None


class ConfidenceComponents(BaseModel):
    retrieval_similarity: float = 0.0
    rerank_score: float = 0.0
    candidate_agreement: float = 0.0
    evidence_coverage: float = 0.0


class ConfidenceInfo(BaseModel):
    score: float
    band: Band
    threshold: float
    components: ConfidenceComponents
    rationale: str = ""


class MissingEvidence(BaseModel):
    kind: str
    detail: str
    needed_to_decide: bool = True


class NomRequirement(BaseModel):
    nom: str
    numeral: int | None = None
    numeral_meaning: str | None = None
    scope: str | None = None
    annex_page: int | None = None
    citation_id: str | None = None


class NationalNoteRef(BaseModel):
    chapter: str
    note_number: str
    citation_id: str | None = None


class GirRuleRef(BaseModel):
    rule_id: str
    label: str
    citation_id: str | None = None


class RelatedRequirements(BaseModel):
    noms: list[NomRequirement] = Field(default_factory=list)
    national_notes: list[NationalNoteRef] = Field(default_factory=list)
    gir_rules: list[GirRuleRef] = Field(default_factory=list)


class Guardrails(BaseModel):
    input: str = "pass"
    retrieval: str = "pass"
    output: str = "pass"
    citation_coverage: float = 0.0
    unsupported_claims_removed: int = 0


class ReviewInfo(BaseModel):
    required: bool = True
    state: str = "pending"
    endpoint: str | None = None
    disclaimer: str = (
        "Sugerencia de apoyo a la revisión humana. No constituye una determinación "
        "legal ni una clasificación arancelaria vinculante."
    )


class GenerationInfo(BaseModel):
    model: str | None = None
    fallback_used: bool = False
    prompt_version: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    cache_hit: str = "miss"


class TraceInfo(BaseModel):
    latency_ms: int = 0
    stages_ms: dict[str, float] = Field(default_factory=dict)
    retrieved_chunk_ids: list[str] = Field(default_factory=list)


class ErrorBody(BaseModel):
    code: str
    message: str
    min_chars: int | None = None
    details: list[dict[str, Any]] | None = None


class ClassificationResponse(BaseModel):
    request_id: str
    trace_id: str
    status: Status
    abstained: bool
    query: QueryInfo | None = None
    result: ResultInfo | None = None
    candidates: list[Candidate] = Field(default_factory=list)
    # The candidate the generator chose (the result when answered, or the model's
    # pick on an abstained answer; spec 025). The abstained card header shows
    # this candidate instead of the retrieval rank-1 when present.
    chosen_candidate: Candidate | None = None
    justification: Justification | None = None
    citations: list[Citation] = Field(default_factory=list)
    confidence: ConfidenceInfo | None = None
    missing_evidence: list[MissingEvidence] = Field(default_factory=list)
    related_requirements: RelatedRequirements = Field(default_factory=RelatedRequirements)
    guardrails: Guardrails = Field(default_factory=Guardrails)
    review: ReviewInfo = Field(default_factory=ReviewInfo)
    generation: GenerationInfo = Field(default_factory=GenerationInfo)
    trace: TraceInfo = Field(default_factory=TraceInfo)
    error: ErrorBody | None = None


class ScopeVerdict(BaseModel):
    """Structured output of the tiny scope classifier (plan §4.14)."""

    in_scope: bool
    reason_code: Literal[
        "product_classification",
        "rate_question",
        "prompt_injection",
        "recipe",
        "dining_recommendation",
        "chitchat",
        "other_domain",
    ]


class ReformulationExtracted(BaseModel):
    product_terms: list[str] = Field(default_factory=list)
    material: str | None = None
    use: str | None = None
    presentation: str | None = None
    brand_or_model: str | None = None
    origin_country: str | None = None
    destination_regime: Regime | None = None
    hinted_codes: list[str] = Field(default_factory=list)
    rate_question: bool = False
    missing_facets: list[str] = Field(default_factory=list)


class ReformulationResult(BaseModel):
    """Structured output of the query reformulator."""

    search_query: str
    variants: list[str] = Field(default_factory=list)
    extracted: ReformulationExtracted = Field(default_factory=ReformulationExtracted)
    confidence: float = Field(default=0.5, ge=0, le=1)


class GroundedStep(BaseModel):
    step: int
    claim: str
    evidence_chunk_ids: list[str] = Field(default_factory=list)
    rule_id: str | None = None


class GroundedAnswer(BaseModel):
    """Structured output of the grounded generator."""

    summary: str
    steps: list[GroundedStep] = Field(default_factory=list)
    chosen_chunk_id: str
    missing_evidence: list[MissingEvidence] = Field(default_factory=list)


class ConversationSummary(BaseModel):
    id: str
    name: str
    created_at: str
    message_count: int = 0


class ConversationList(BaseModel):
    conversations: list[ConversationSummary]
    days: int


class ConversationCreated(BaseModel):
    id: str
    created_at: str
    name: str


class ConversationMessage(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    created_at: str
    query_text: str | None = None
    request_id: str | None = None
    classification_status: str | None = None
    confidence_score: int | None = None
    result_code: str | None = None
    result_description: str | None = None
    answer_json: dict[str, Any] | None = None


class ConversationDetail(BaseModel):
    id: str
    created_at: str
    name: str
    message_count: int
    messages: list[ConversationMessage]


class PostMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=10, max_length=2000)
    idempotency_key: str | None = Field(default=None, max_length=128)


class PostMessageResponse(BaseModel):
    user_message: ConversationMessage
    assistant_message: ConversationMessage
    answer: ClassificationResponse


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer: str = Field(min_length=1, max_length=120)
    decision: Literal["accepted", "rejected", "modified"]
    final_code: str | None = Field(default=None, max_length=20)
    comment: str | None = Field(default=None, max_length=2000)


class ReviewRecord(BaseModel):
    request_id: str
    reviewer: str
    decision: str
    final_code: str | None = None
    comment: str | None = None
    reviewed_at: str


class TraceEventOut(BaseModel):
    stage: str
    at: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class TraceResponse(BaseModel):
    trace_id: str
    events: list[TraceEventOut]


class ChunkResponse(BaseModel):
    chunk_id: str
    document_id: str
    text: str
    token_count: int
    metadata: dict[str, Any]


class IngestRunSummary(BaseModel):
    id: str
    mode: str
    status: str
    rows: int = 0
    chunks: int = 0
    duration_ms: int = 0
    created_at: str | None = None
