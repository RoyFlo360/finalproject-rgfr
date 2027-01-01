"""Golden-set threshold gate against the real Postgres corpus (@real_data + @postgres).

Runs ``evals/run.py`` in-process (``FakeLLM``, ``LLM_FAKE=true``) over the
active Postgres snapshot and asserts the ``evals/thresholds.json`` gate passes
with no metric failures (spec 006, spec 021). The conftest marker logic skips
this test unless both the arancel-mx snapshot and ``TEST_DATABASE_URL`` are
present, so the hermetic suite only collects it.
"""

from __future__ import annotations

import pytest

from tests.conftest import snapshot_dir, test_database_url


@pytest.mark.postgres
@pytest.mark.real_data
def test_golden_set_meets_every_threshold_against_the_real_corpus(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = test_database_url()
    assert database_url is not None, "the postgres marker should have skipped this test"
    assert snapshot_dir() is not None, "the real_data marker should have skipped this test"

    # ``evals.run._make_transport`` builds the app from ``get_settings()``,
    # which reads the environment. Point DATABASE_URL at TEST_DATABASE_URL,
    # force LLM_FAKE=true (no provider calls) and keep the run out of the repo
    # evals/logs_agent_trace/ directory and away from startup ingestion.
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("LLM_FAKE", "true")
    monkeypatch.setenv("AGENT_TRACE_LOG_ENABLED", "false")
    monkeypatch.setenv("AUTO_INGEST_ON_START", "false")

    from customs_rag.shared.config import get_settings
    from customs_rag.shared.dependencies import reset_engines

    get_settings.cache_clear()
    reset_engines()
    try:
        from evals import run as evals_run

        args = evals_run.parse_args([])
        summary = evals_run.run(args)
    finally:
        get_settings.cache_clear()
        reset_engines()

    assert summary["evaluated"] > 0, summary
    assert summary["gate"]["passed"] is True, summary["gate"]["failures"]
    assert summary["gate"]["failures"] == []
