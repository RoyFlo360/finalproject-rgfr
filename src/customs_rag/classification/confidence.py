"""Deterministic confidence rubric (plan 4.11/4.12): weighted components and bands."""

from __future__ import annotations

from customs_rag.classification.schemas import Band, ConfidenceComponents, ConfidenceInfo

WEIGHTS = (0.40, 0.30, 0.15, 0.15)
HIGH_BAND = 0.75
MEDIUM_BAND = 0.50


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _band(score: float, *, abstained: bool) -> Band:
    if abstained:
        return "insufficient"
    if score >= HIGH_BAND:
        return "high"
    if score >= MEDIUM_BAND:
        return "medium"
    return "low"


def compute_confidence(
    *,
    retrieval_similarity: float,
    rerank_score: float,
    candidate_agreement: float,
    evidence_coverage: float,
    threshold: float,
    abstained: bool = False,
) -> ConfidenceInfo:
    """Weighted 0.40/0.30/0.15/0.15 rubric. Inputs are clamped to [0, 1]; score rounded 4dp."""
    a = _clamp(retrieval_similarity)
    b = _clamp(rerank_score)
    c = _clamp(candidate_agreement)
    d = _clamp(evidence_coverage)
    score = round(WEIGHTS[0] * a + WEIGHTS[1] * b + WEIGHTS[2] * c + WEIGHTS[3] * d, 4)
    band = _band(score, abstained=abstained)
    rationale = (
        f"Similitud de recuperación {a:.2f}, rerank {b:.2f}, acuerdo entre candidatos "
        f"{c:.2f}, cobertura de evidencia {d:.2f} → puntaje {score:.4f} "
        f"({band}); umbral {threshold:.2f}. Es una sugerencia para revisión humana."
    )
    if abstained:
        rationale = (
            f"Evidencia insuficiente o por debajo del umbral {threshold:.2f} "
            f"(puntaje {score:.4f}): {rationale}"
        )
    return ConfidenceInfo(
        score=score,
        band=band,
        threshold=threshold,
        components=ConfidenceComponents(
            retrieval_similarity=a,
            rerank_score=b,
            candidate_agreement=c,
            evidence_coverage=d,
        ),
        rationale=rationale,
    )
