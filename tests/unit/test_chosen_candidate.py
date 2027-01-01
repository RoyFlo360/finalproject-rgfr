"""Unit tests: the abstained-header chosen candidate field (spec 025)."""

from __future__ import annotations

from customs_rag.classification.schemas import Candidate
from customs_rag.classification.service import _chosen_candidate
from customs_rag.retrieval.ports import ScoredChunk


def test_chosen_candidate_returns_the_ranked_candidate_by_chunk_id() -> None:
    chunk = ScoredChunk(chunk_id="chunk_node_22011002", document_id="doc", text="x")
    candidates = [
        Candidate(rank=1, code="2705000100", formatted_code="2705.00.01 00", chunk_id="chunk_node_2705000100"),
        Candidate(rank=3, code="22011002", formatted_code="2201.10.02", chunk_id="chunk_node_22011002"),
    ]
    chosen = _chosen_candidate(chunk, candidates)
    assert chosen is not None
    assert chosen.rank == 3
    assert chosen.formatted_code == "2201.10.02"


def test_chosen_candidate_synthesizes_one_for_tool_evidence_outside_the_ranking() -> None:
    chunk = ScoredChunk(
        chunk_id="chunk_node_22011002",
        document_id="doc",
        text="x",
        metadata={"code": "22011002", "formatted_code": "2201.10.02", "description": "Agua mineral."},
    )
    chosen = _chosen_candidate(chunk, [])
    assert chosen is not None
    assert chosen.chunk_id == "chunk_node_22011002"
    assert chosen.formatted_code == "2201.10.02"
    assert chosen.reason == "Agua mineral."
    assert chosen.rank == 0


def test_chosen_candidate_is_none_without_a_chosen_chunk() -> None:
    assert _chosen_candidate(None, []) is None
