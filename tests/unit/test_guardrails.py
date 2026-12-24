"""Unit tests: output guardrails (citation coverage, unsupported claims, labels)."""

from __future__ import annotations

from customs_rag.classification.guardrails import apply_output_guardrails, build_citations

from customs_rag.classification.schemas import GroundedAnswer, GroundedStep, MissingEvidence
from customs_rag.retrieval.ports import ScoredChunk

FRACCION_NODE = "chunk_node_04021001"
NOTE_CHUNK = "chunk_note_04_1"


def _node(chunk_id: str = FRACCION_NODE) -> ScoredChunk:
    return ScoredChunk(
        chunk_id=chunk_id,
        document_id="doc_node_04021001",
        text="Leche en polvo o en pastillas.",
        metadata={
            "kind": "tariff_node",
            "level": "fraccion8",
            "code": "04021001",
            "formatted_code": "0402.10.01",
            "record_id": "rec_04021001",
            "dataset_version": "2026.12.23.r0001",
        },
        score=0.9,
    )


def _note() -> ScoredChunk:
    return ScoredChunk(
        chunk_id=NOTE_CHUNK,
        document_id="doc_note_04_1",
        text="Nota nacional 1 del capítulo 04.",
        metadata={"kind": "national_note", "chapter": "04", "note_number": 1},
        score=0.7,
    )


def _answer(steps: list[GroundedStep], chosen: str = FRACCION_NODE) -> GroundedAnswer:
    return GroundedAnswer(
        summary="Sugerencia basada en la evidencia recuperada.",
        steps=steps,
        chosen_chunk_id=chosen,
        missing_evidence=[MissingEvidence(kind="material", detail="No se indicó el material.")],
    )


def test_uncited_step_is_removed_and_counted() -> None:
    answer = _answer(
        [
            GroundedStep(
                step=1,
                claim="La leche en polvo se clasifica aquí.",
                evidence_chunk_ids=[FRACCION_NODE],
            ),
            GroundedStep(
                step=2, claim="Afirmación sin evidencia.", evidence_chunk_ids=["chunk_missing"]
            ),
        ]
    )
    result = apply_output_guardrails(answer, [_node(), _note()])
    assert [step.claim for step in result.steps] == ["La leche en polvo se clasifica aquí."]
    assert result.removed_claims == 1
    assert result.coverage == 0.5


def test_step_with_empty_evidence_is_removed() -> None:
    answer = _answer(
        [
            GroundedStep(step=1, claim="Con evidencia.", evidence_chunk_ids=[FRACCION_NODE]),
            GroundedStep(step=2, claim="Sin evidencia."),
        ]
    )
    result = apply_output_guardrails(answer, [_node()])
    assert len(result.steps) == 1
    assert result.removed_claims == 1


def test_mixed_evidence_keeps_only_existing_ids_and_sets_citation_ids() -> None:
    answer = _answer(
        [
            GroundedStep(
                step=1,
                claim="Cita parcialmente válida.",
                evidence_chunk_ids=[FRACCION_NODE, "chunk_missing", NOTE_CHUNK],
            )
        ]
    )
    result = apply_output_guardrails(answer, [_node(), _note()])
    assert len(result.steps) == 1
    kept = result.steps[0]
    assert kept.evidence_chunk_ids == [FRACCION_NODE, NOTE_CHUNK]
    assert kept.citation_ids
    assert all(cid.startswith("cit_") for cid in kept.citation_ids)
    assert result.removed_claims == 0
    assert result.coverage == 1.0


def test_citations_are_citation_objects_linked_to_chunks() -> None:
    answer = _answer(
        [
            GroundedStep(
                step=1, claim="Leche en polvo.", evidence_chunk_ids=[FRACCION_NODE, NOTE_CHUNK]
            )
        ]
    )
    result = apply_output_guardrails(answer, [_node(), _note()])
    assert len(result.citations) == 2
    ids = [citation.citation_id for citation in result.citations]
    assert all(cid.startswith("cit_") for cid in ids)
    assert len(set(ids)) == 2
    by_chunk = {citation.chunk_id: citation for citation in result.citations}
    assert by_chunk[FRACCION_NODE].kind == "tariff_node"
    assert by_chunk[FRACCION_NODE].code == "04021001"
    assert by_chunk[NOTE_CHUNK].kind == "national_note"
    assert set(result.steps[0].citation_ids) == set(ids)


def test_chosen_chunk_is_resolved_when_present_and_none_when_unknown() -> None:
    steps = [GroundedStep(step=1, claim="Con evidencia.", evidence_chunk_ids=[FRACCION_NODE])]
    resolved = apply_output_guardrails(_answer(steps), [_node(), _note()])
    assert resolved.chosen_chunk is not None
    assert resolved.chosen_chunk.chunk_id == FRACCION_NODE
    assert resolved.summary == "Sugerencia basada en la evidencia recuperada."
    unknown = apply_output_guardrails(_answer(steps, chosen="chunk_ghost"), [_node(), _note()])
    assert unknown.chosen_chunk is None


def test_build_citations_maps_chunk_id_to_citation() -> None:
    citations = build_citations([_node(), _note()])
    assert isinstance(citations, dict)
    assert set(citations) == {FRACCION_NODE, NOTE_CHUNK}
    assert all(cid.startswith("cit_") for cid in citations.values())
    assert all(c.chunk_id == chunk_id for chunk_id, c in citations.items())


def test_label_for_fraccion_node() -> None:
    citation = build_citations([_node()])[FRACCION_NODE]
    assert citation.label == "Fracción 0402.10.01"
    assert citation.level == "fraccion8"
    assert citation.kind == "tariff_node"


def test_label_for_hs4_node_is_partida() -> None:
    meta = {"kind": "tariff_node", "level": "hs4", "code": "0402", "formatted_code": "04.02"}
    chunk = ScoredChunk("chunk_node_0402", "doc_node_0402", "Leche y nata (crema).", meta, 0.5)
    citation = build_citations([chunk])["chunk_node_0402"]
    assert citation.label == "Partida 04.02"


def test_label_for_national_note() -> None:
    citation = build_citations([_note()])[NOTE_CHUNK]
    assert citation.label == "Nota nacional capítulo 04, nota 1"
    assert citation.kind == "national_note"
