"""Unit tests: deterministic confidence rubric (weights, clamping, bands)."""

from __future__ import annotations

import pytest

from customs_rag.classification.confidence import compute_confidence

THRESHOLD = 0.70


def test_weighted_formula_matches_contract_and_is_high() -> None:
    info = compute_confidence(
        retrieval_similarity=0.8,
        rerank_score=0.7,
        candidate_agreement=0.6,
        evidence_coverage=1.0,
        threshold=THRESHOLD,
    )
    assert info.score == pytest.approx(0.77)
    assert info.band == "high"
    assert info.threshold == THRESHOLD


@pytest.mark.parametrize(
    ("value", "band"),
    [(0.75, "high"), (0.74, "medium"), (0.50, "medium"), (0.49, "low")],
)
def test_band_boundaries_from_uniform_components(value: float, band: str) -> None:
    info = compute_confidence(
        retrieval_similarity=value,
        rerank_score=value,
        candidate_agreement=value,
        evidence_coverage=value,
        threshold=THRESHOLD,
    )
    assert info.score == pytest.approx(value)
    assert info.band == band


def test_abstained_forces_insufficient_band() -> None:
    info = compute_confidence(
        retrieval_similarity=0.9,
        rerank_score=0.9,
        candidate_agreement=0.9,
        evidence_coverage=0.9,
        threshold=THRESHOLD,
        abstained=True,
    )
    assert info.band == "insufficient"


def test_components_and_threshold_are_echoed() -> None:
    info = compute_confidence(
        retrieval_similarity=0.61,
        rerank_score=0.52,
        candidate_agreement=0.43,
        evidence_coverage=0.34,
        threshold=0.65,
    )
    assert info.threshold == pytest.approx(0.65)
    assert info.components.retrieval_similarity == pytest.approx(0.61)
    assert info.components.rerank_score == pytest.approx(0.52)
    assert info.components.candidate_agreement == pytest.approx(0.43)
    assert info.components.evidence_coverage == pytest.approx(0.34)


@pytest.mark.parametrize("raw", [1.5, 99.0])
def test_values_above_one_are_clamped(raw: float) -> None:
    info = compute_confidence(
        retrieval_similarity=raw,
        rerank_score=raw,
        candidate_agreement=raw,
        evidence_coverage=raw,
        threshold=THRESHOLD,
    )
    assert info.score == pytest.approx(1.0)
    assert info.band == "high"


@pytest.mark.parametrize("raw", [-0.5, -12.0])
def test_values_below_zero_are_clamped(raw: float) -> None:
    info = compute_confidence(
        retrieval_similarity=raw,
        rerank_score=raw,
        candidate_agreement=raw,
        evidence_coverage=raw,
        threshold=THRESHOLD,
    )
    assert info.score == pytest.approx(0.0)
    assert info.band == "low"


def test_score_is_rounded_to_four_decimals() -> None:
    info = compute_confidence(
        retrieval_similarity=0.7777,
        rerank_score=0.6,
        candidate_agreement=0.5,
        evidence_coverage=0.4,
        threshold=THRESHOLD,
    )
    assert info.score == pytest.approx(0.6261, abs=1e-9)


def test_rationale_is_a_non_empty_string() -> None:
    info = compute_confidence(
        retrieval_similarity=0.8,
        rerank_score=0.7,
        candidate_agreement=0.6,
        evidence_coverage=1.0,
        threshold=THRESHOLD,
    )
    assert isinstance(info.rationale, str)
    assert info.rationale.strip()
