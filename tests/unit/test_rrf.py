"""Unit tests: reciprocal rank fusion (RRF) math, dedupe, ties and the k parameter."""

from __future__ import annotations

import pytest

from customs_rag.retrieval.fusion import rrf_fuse
from customs_rag.retrieval.ports import ScoredChunk

DEFAULT_K = 60


def _chunk(
    chunk_id: str,
    *,
    score: float = 0.0,
    text: str | None = None,
    metadata: dict | None = None,
    document_id: str | None = None,
) -> ScoredChunk:
    return ScoredChunk(
        chunk_id=chunk_id,
        document_id=document_id or f"doc_{chunk_id}",
        text=text if text is not None else f"text of {chunk_id}",
        metadata=dict(metadata) if metadata is not None else {},
        score=score,
    )


def test_two_known_lists_are_fused_in_the_expected_order() -> None:
    vector = [
        _chunk("chunk_a", score=0.9),
        _chunk("chunk_b", score=0.8),
        _chunk("chunk_c", score=0.7),
    ]
    lexical = [_chunk("chunk_b", score=12.0), _chunk("chunk_d", score=8.0)]

    fused = rrf_fuse([vector, lexical])

    assert [entry.chunk_id for entry in fused] == ["chunk_b", "chunk_a", "chunk_d", "chunk_c"]
    assert all(isinstance(entry, ScoredChunk) for entry in fused)
    scores = {entry.chunk_id: entry.score for entry in fused}
    assert scores["chunk_b"] == pytest.approx(1 / (DEFAULT_K + 1) + 1 / (DEFAULT_K + 2))
    assert scores["chunk_a"] == pytest.approx(1 / (DEFAULT_K + 1))
    assert scores["chunk_d"] == pytest.approx(1 / (DEFAULT_K + 2))
    assert scores["chunk_c"] == pytest.approx(1 / (DEFAULT_K + 3))


def test_chunk_present_in_both_lists_gets_the_sum_of_both_contributions() -> None:
    first = [_chunk("chunk_a"), _chunk("chunk_shared")]
    second = [_chunk("chunk_shared"), _chunk("chunk_b")]

    fused = rrf_fuse([first, second])

    shared = [entry for entry in fused if entry.chunk_id == "chunk_shared"]
    assert len(shared) == 1
    assert shared[0].score == pytest.approx(1 / (DEFAULT_K + 2) + 1 / (DEFAULT_K + 1))
    assert fused[0].chunk_id == "chunk_shared"
    assert len(fused) == 3


def test_tie_is_broken_by_chunk_id_ascending() -> None:
    fused = rrf_fuse([[_chunk("chunk_b")], [_chunk("chunk_a")]])

    assert [entry.chunk_id for entry in fused] == ["chunk_a", "chunk_b"]
    assert fused[0].score == pytest.approx(fused[1].score)


def test_duplicate_chunk_ids_collapse_to_one_entry() -> None:
    fused = rrf_fuse(
        [[_chunk("chunk_a"), _chunk("chunk_b")], [_chunk("chunk_b"), _chunk("chunk_a")]]
    )

    assert len(fused) == 2
    # Both chunks collect rank 1 + rank 2 across the two lists: identical scores, tie-break asc.
    assert [entry.chunk_id for entry in fused] == ["chunk_a", "chunk_b"]
    for entry in fused:
        assert entry.score == pytest.approx(1 / (DEFAULT_K + 1) + 1 / (DEFAULT_K + 2))


def test_empty_input_returns_an_empty_list() -> None:
    assert rrf_fuse([]) == []
    assert rrf_fuse([[], []]) == []


def test_default_k_is_sixty() -> None:
    fused = rrf_fuse([[_chunk("chunk_a"), _chunk("chunk_b"), _chunk("chunk_c")]])

    assert [entry.chunk_id for entry in fused] == ["chunk_a", "chunk_b", "chunk_c"]
    assert fused[0].score == pytest.approx(1 / 61)
    assert fused[1].score == pytest.approx(1 / 62)
    assert fused[2].score == pytest.approx(1 / 63)


def test_k_parameter_is_respected() -> None:
    fused = rrf_fuse([[_chunk("chunk_a"), _chunk("chunk_b")]], k=10)

    assert fused[0].score == pytest.approx(1 / 11)
    assert fused[1].score == pytest.approx(1 / 12)

    small_k = rrf_fuse([[_chunk("chunk_a")], [_chunk("chunk_b")]], k=1)
    assert [entry.chunk_id for entry in small_k] == ["chunk_a", "chunk_b"]
    assert small_k[0].score == pytest.approx(0.5)
    assert small_k[1].score == pytest.approx(0.5)


def test_metadata_and_text_come_from_the_best_ranked_occurrence() -> None:
    rank_two_occurrence = _chunk(
        "chunk_a",
        document_id="doc_rank_two",
        text="from the lower-ranked occurrence",
        metadata={"source": "vector"},
    )
    rank_one_occurrence = _chunk(
        "chunk_a",
        document_id="doc_rank_one",
        text="from the best-ranked occurrence",
        metadata={"source": "lexical"},
    )
    filler = _chunk("chunk_z")

    fused = rrf_fuse([[filler, rank_two_occurrence], [rank_one_occurrence]])

    entry = next(item for item in fused if item.chunk_id == "chunk_a")
    assert entry.text == "from the best-ranked occurrence"
    assert entry.metadata == {"source": "lexical"}
    assert entry.document_id == "doc_rank_one"
    assert entry.score == pytest.approx(1 / (DEFAULT_K + 2) + 1 / (DEFAULT_K + 1))


def test_metadata_and_text_come_from_the_first_occurrence_on_a_rank_tie() -> None:
    first = _chunk(
        "chunk_a", document_id="doc_first", text="first", metadata={"source": "vector"}
    )
    second = _chunk(
        "chunk_a", document_id="doc_second", text="second", metadata={"source": "lexical"}
    )

    fused = rrf_fuse([[first], [second]])

    assert len(fused) == 1
    assert fused[0].text == "first"
    assert fused[0].metadata == {"source": "vector"}
    assert fused[0].document_id == "doc_first"


def test_fusing_does_not_mutate_the_input_chunks() -> None:
    original = _chunk("chunk_a", score=0.9)

    fused = rrf_fuse([[original]])

    assert original.score == 0.9
    assert fused[0].score == pytest.approx(1 / 61)
    assert fused[0].score != original.score
