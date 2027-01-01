"""Unit tests: reranker factory default-on, graceful no-op and fake cross-encoder."""

from __future__ import annotations

import ast
import sys
import types
from pathlib import Path

import pytest
from structlog.testing import capture_logs

from customs_rag.retrieval import rerank as rerank_module
from customs_rag.retrieval.ports import ScoredChunk
from customs_rag.retrieval.rerank import (
    CrossEncoderReranker,
    NoopReranker,
    build_reranker,
)
from customs_rag.shared.config import Settings
from tests.conftest import build_settings

_SCORES_BY_TEXT = {
    "text of chunk_a": 0.1,
    "text of chunk_b": 0.9,
    "text of chunk_c": 0.5,
}


def _chunk(chunk_id: str) -> ScoredChunk:
    return ScoredChunk(
        chunk_id=chunk_id,
        document_id=f"doc_{chunk_id}",
        text=f"text of {chunk_id}",
        metadata={"code": chunk_id},
        score=0.0,
    )


class _ScriptedCrossEncoder:
    """Fake ``sentence_transformers.CrossEncoder`` returning scripted scores."""

    instances: list[_ScriptedCrossEncoder] = []

    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
        self.predict_calls: list[list[tuple[str, str]]] = []
        _ScriptedCrossEncoder.instances.append(self)

    def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
        self.predict_calls.append(list(pairs))
        return [_SCORES_BY_TEXT[text] for _, text in pairs]


def _install_fake_sentence_transformers() -> type[_ScriptedCrossEncoder]:
    _ScriptedCrossEncoder.instances = []
    module = types.ModuleType("sentence_transformers")
    module.CrossEncoder = _ScriptedCrossEncoder  # type: ignore[attr-defined]
    return module


def test_rerank_enabled_defaults_to_true(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RERANK_ENABLED", raising=False)

    assert Settings(_env_file=None).RERANK_ENABLED is True


def test_build_reranker_is_a_noop_when_rerank_is_disabled() -> None:
    reranker = build_reranker(build_settings(RERANK_ENABLED=False))

    assert isinstance(reranker, NoopReranker)


def test_build_reranker_is_noop_with_warning_when_sentence_transformers_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    settings = build_settings(RERANK_ENABLED=True)

    with capture_logs() as logs:
        reranker = build_reranker(settings)

    assert isinstance(reranker, NoopReranker)
    warnings = [entry for entry in logs if entry.get("event") == "reranker_unavailable"]
    assert len(warnings) == 1
    assert warnings[0]["log_level"] == "warning"
    assert warnings[0]["model"] == settings.RERANK_MODEL
    assert warnings[0]["error_type"] in {"ImportError", "ModuleNotFoundError"}


def test_build_reranker_returns_cross_encoder_when_sentence_transformers_is_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(
        sys.modules, "sentence_transformers", _install_fake_sentence_transformers()
    )
    settings = build_settings(RERANK_ENABLED=True)

    reranker = build_reranker(settings)

    assert isinstance(reranker, CrossEncoderReranker)
    assert reranker.model_name == settings.RERANK_MODEL
    assert reranker.name == f"cross-encoder:{settings.RERANK_MODEL}"
    # Lazy: constructing the reranker does not load the model yet.
    assert _ScriptedCrossEncoder.instances == []


def test_cross_encoder_reranker_sets_scores_orders_descending_and_slices_top_k(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(
        sys.modules, "sentence_transformers", _install_fake_sentence_transformers()
    )
    reranker = build_reranker(build_settings(RERANK_ENABLED=True))
    chunks = [_chunk("chunk_a"), _chunk("chunk_b"), _chunk("chunk_c")]

    result = reranker.rerank("leche en polvo", chunks, top_k=2)

    assert [chunk.chunk_id for chunk in result] == ["chunk_b", "chunk_c"]
    assert result[0].rerank_score == pytest.approx(0.71095, abs=1e-4)
    assert result[1].rerank_score == pytest.approx(0.62246, abs=1e-4)
    # The input chunks are not mutated.
    assert [chunk.rerank_score for chunk in chunks] == [None, None, None]
    assert len(_ScriptedCrossEncoder.instances) == 1
    model = _ScriptedCrossEncoder.instances[0]
    assert model.model_name == build_settings().RERANK_MODEL
    assert model.predict_calls == [
        [
            ("leche en polvo", "text of chunk_a"),
            ("leche en polvo", "text of chunk_b"),
            ("leche en polvo", "text of chunk_c"),
        ]
    ]


def test_cross_encoder_reranker_returns_empty_without_loading_the_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(
        sys.modules, "sentence_transformers", _install_fake_sentence_transformers()
    )
    reranker = build_reranker(build_settings(RERANK_ENABLED=True))

    assert reranker.rerank("leche en polvo", [], top_k=5) == []
    assert _ScriptedCrossEncoder.instances == []


def test_rerank_module_has_no_module_level_sentence_transformers_or_torch_import() -> None:
    source = Path(rerank_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.append(node.module or "")

    offenders = [
        name
        for name in imported
        if name in {"sentence_transformers", "torch"}
        or name.startswith(("sentence_transformers.", "torch."))
    ]
    assert offenders == []


def test_cross_encoder_reranker_keeps_the_sentence_transformers_import_lazy() -> None:
    source = Path(rerank_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)

    assert "sentence_transformers" in imports


def test_sigmoid_maps_raw_logits_into_the_unit_rubric_range() -> None:
    from customs_rag.retrieval.rerank import _sigmoid

    assert _sigmoid(0.0) == pytest.approx(0.5)
    assert _sigmoid(20.0) == pytest.approx(1.0, abs=1e-6)
    assert _sigmoid(-20.0) == pytest.approx(0.0, abs=1e-6)
    assert 0.0 < _sigmoid(0.9) < _sigmoid(2.0) < 1.0
    assert _sigmoid(-0.9) == pytest.approx(1.0 - _sigmoid(0.9))


# --- spec 027: reranker status and startup prefetch -------------------------


def test_reranker_status_disabled_when_rerank_is_off() -> None:
    from customs_rag.retrieval.rerank import NoopReranker

    reranker = build_reranker(build_settings(RERANK_ENABLED=False))
    assert isinstance(reranker, NoopReranker)
    assert reranker.status.state == "disabled"
    assert reranker.status.as_dict()["enabled"] is False


def test_reranker_status_unavailable_when_sentence_transformers_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    reranker = build_reranker(build_settings(RERANK_ENABLED=True))
    assert isinstance(reranker, NoopReranker)
    assert reranker.status.state == "unavailable"
    assert reranker.status.detail == "ImportError"


def test_reranker_status_is_pending_until_prefetch_and_ready_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(
        sys.modules, "sentence_transformers", _install_fake_sentence_transformers()
    )
    reranker = build_reranker(build_settings(RERANK_ENABLED=True))
    assert isinstance(reranker, CrossEncoderReranker)
    assert reranker.status.state == "pending"
    downloads: list[str] = []
    monkeypatch.setattr(
        reranker, "_download_weights", lambda: downloads.append(reranker.model_name)
    )

    status = reranker.prefetch()

    assert downloads == [build_settings().RERANK_MODEL]
    assert status.state == "ready"
    assert status.as_dict()["progress"] is None
    assert len(_ScriptedCrossEncoder.instances) == 1


def test_prefetch_failure_marks_the_status_unavailable_and_rerank_degrades(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _BrokenCrossEncoder:
        def __init__(self, model_name: str) -> None:
            raise OSError("weights missing")

    module = types.ModuleType("sentence_transformers")
    module.CrossEncoder = _BrokenCrossEncoder  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "sentence_transformers", module)
    reranker = build_reranker(build_settings(RERANK_ENABLED=True))
    assert isinstance(reranker, CrossEncoderReranker)
    monkeypatch.setattr(reranker, "_download_weights", lambda: None)

    status = reranker.prefetch()

    assert status.state == "unavailable"
    assert status.detail == "OSError"
    chunks = [_chunk("chunk_a"), _chunk("chunk_b")]
    result = reranker.rerank("leche en polvo", chunks, top_k=2)
    assert [chunk.chunk_id for chunk in result] == ["chunk_a", "chunk_b"]
    assert all(chunk.rerank_score is None for chunk in result)


def test_reranker_status_progress_is_computed_from_bytes() -> None:
    from customs_rag.retrieval.rerank import RerankerStatus

    status = RerankerStatus(state="downloading", model="m", downloaded_bytes=25, total_bytes=100)
    assert status.progress == pytest.approx(0.25)
    assert status.as_dict()["progress"] == pytest.approx(0.25)
    assert status.as_dict()["state"] == "downloading"
    assert RerankerStatus(state="downloading").progress is None


def test_progress_tqdm_tracks_downloaded_bytes_only_on_the_downloading_bar() -> None:
    import pytest as _pytest

    _pytest.importorskip("tqdm")
    from customs_rag.retrieval.rerank import RerankerStatus, _progress_tqdm

    status = RerankerStatus(state="downloading")
    cls = _progress_tqdm(status)
    bytes_bar = cls(desc="Downloading bytes", total=1000, disable=True)
    other_bar = cls(desc="Fetching 2 files", total=2, disable=True)
    bytes_bar.update(300)
    bytes_bar.update(200)
    other_bar.update(1)
    assert status.downloaded_bytes == 500
    assert status.total_bytes == 1000
    assert status.progress == pytest.approx(0.5)
