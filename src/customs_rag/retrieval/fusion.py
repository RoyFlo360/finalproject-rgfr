"""Reciprocal rank fusion over ranked chunk lists."""

from __future__ import annotations

from dataclasses import replace

from customs_rag.retrieval.ports import ScoredChunk


def rrf_fuse(lists: list[list[ScoredChunk]], k: int = 60) -> list[ScoredChunk]:
    """Fuse ranked lists with RRF: score = sum 1/(k + rank), deduped by chunk_id."""
    chosen: dict[str, ScoredChunk] = {}
    best_rank: dict[str, int] = {}
    scores: dict[str, float] = {}

    for ranked in lists:
        for rank, chunk in enumerate(ranked, start=1):
            contribution = 1.0 / (k + rank)
            cid = chunk.chunk_id
            if cid not in chosen:
                chosen[cid] = chunk
                best_rank[cid] = rank
                scores[cid] = contribution
                continue
            scores[cid] += contribution
            if rank < best_rank[cid]:
                best_rank[cid] = rank
                chosen[cid] = chunk

    fused = [
        replace(chosen[cid], metadata=dict(chosen[cid].metadata or {}), score=scores[cid])
        for cid in chosen
    ]
    fused.sort(key=lambda chunk: (-chunk.score, chunk.chunk_id))
    return fused
