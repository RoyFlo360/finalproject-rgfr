"""Pins the scheduled quality workflow (.github/workflows/quality.yml) as data.

Reads the workflow as YAML; no network, no Docker, no GitHub dispatch. The
workflow carries the heavy jobs that must never run on every push (rules/testing.md
§12, rules/qa.md §6): performance tests and mutmut mutation testing, triggered
only by workflow_dispatch and a weekly schedule. The main ci.yml graph stays
untouched.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "quality.yml"
CI_WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
PYPROJECT = ROOT / "pyproject.toml"

MUTMUT_SOURCE_PATHS = (
    "src/customs_rag/classification/confidence.py",
    "src/customs_rag/classification/guardrails.py",
    "src/customs_rag/classification/scope_gate.py",
    "src/customs_rag/classification/agent.py",
    "src/customs_rag/classification/tools.py",
    "src/customs_rag/retrieval/fusion.py",
    "src/customs_rag/retrieval/rerank.py",
    "src/customs_rag/corpus/normalization.py",
    "src/customs_rag/corpus/chunking.py",
)


def _workflow() -> dict[str, Any]:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _ci_workflow() -> dict[str, Any]:
    return yaml.safe_load(CI_WORKFLOW.read_text(encoding="utf-8"))


def _on(workflow: dict[str, Any]) -> dict[str, Any]:
    # YAML 1.1 parses the bare key `on` as boolean True.
    return workflow.get("on") or workflow.get(True) or {}


def _steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    return list(job.get("steps", []))


def _run_text(job: dict[str, Any]) -> str:
    return "\n".join(str(step.get("run", "")) for step in _steps(job))


def _uses(job: dict[str, Any]) -> list[str]:
    return [
        str(step["uses"])
        for step in _steps(job)
        if step.get("uses") and step.get("run") is None
    ]


def test_quality_workflow_is_valid_yaml_with_the_expected_jobs() -> None:
    workflow = _workflow()
    assert workflow["name"] == "Quality (performance + mutation)"
    jobs = workflow["jobs"]
    assert {"performance", "mutation"} <= set(jobs)
    for job in jobs.values():
        assert job.get("runs-on") == "ubuntu-latest"


def test_triggers_are_manual_and_scheduled_only() -> None:
    triggers = _on(_workflow())
    assert "workflow_dispatch" in triggers
    assert "schedule" in triggers
    assert "push" not in triggers
    assert "pull_request" not in triggers

    schedule = triggers["schedule"]
    assert isinstance(schedule, list) and schedule, "schedule must list at least one cron"
    crons = [entry.get("cron") for entry in schedule if isinstance(entry, dict)]
    assert all(isinstance(cron, str) and cron.strip() for cron in crons)
    # Weekly: five cron fields with a day-of-week (or day-of-month) schedule.
    assert any(" * * 1" in cron or " * * 0" in cron for cron in crons), crons
    assert all(len(cron.split()) == 5 for cron in crons), crons


def test_performance_job_runs_the_performance_marker_subset() -> None:
    performance = _workflow()["jobs"]["performance"]
    runs = _run_text(performance)
    assert "pytest -q -m performance" in runs
    assert "uv sync --frozen --all-groups" in runs
    assert "uv python install 3.14" in runs


def test_mutation_job_runs_mutmut_then_reports_results() -> None:
    mutation = _workflow()["jobs"]["mutation"]
    runs = _run_text(mutation)
    assert "mutmut run" in runs
    # mutmut 3.8.1 `results` is `@click.option("--all", default=False)` without
    # `is_flag`, so the value is required; a bare `--all` exits 2.
    assert "mutmut results --all true" in runs
    assert "uv sync --frozen --all-groups" in runs
    assert "uv python install 3.14" in runs


def test_actions_are_the_pinned_node24_majors() -> None:
    uses = [
        uses
        for job in _workflow()["jobs"].values()
        for uses in _uses(job)
    ]
    pinned = {
        "actions/checkout": "v7",
        "astral-sh/setup-uv": "v10.4.2",
    }
    for action, major in pinned.items():
        matching = [item for item in uses if item.startswith(action + "@")]
        assert matching, f"{action} is not used"
        assert all(item == f"{action}@{major}" for item in matching), matching


def test_uv_setup_enables_caching() -> None:
    for job in _workflow()["jobs"].values():
        setup = [step for step in _steps(job) if step.get("uses") == "astral-sh/setup-uv@v10.4.2"]
        assert setup, "every quality job must install uv via the pinned action"
        for step in setup:
            assert step.get("with", {}).get("enable-cache") is True


def test_top_level_permissions_are_read_only_and_concurrency_cancels_in_progress() -> None:
    workflow = _workflow()
    assert workflow["permissions"] == {"contents": "read"}
    concurrency = workflow["concurrency"]
    assert concurrency["group"] == "quality-${{ github.ref }}"
    assert concurrency["cancel-in-progress"] is True


def test_main_ci_graph_is_unchanged() -> None:
    """The heavy jobs live here; ci.yml keeps its lint -> tests -> verified graph."""
    jobs = _ci_workflow()["jobs"]
    assert {"lint", "image", "regression", "smoke", "ui-smoke", "image-verified"} <= set(jobs)
    assert "performance" not in jobs
    assert "mutation" not in jobs
    assert jobs["image-verified"]["needs"] == ["image", "regression", "smoke", "ui-smoke"]


def test_pyproject_registers_the_performance_marker_and_scoped_mutmut_config() -> None:
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    markers = data["tool"]["pytest"]["ini_options"]["markers"]
    assert any(marker.startswith("performance:") for marker in markers), markers
    assert any(
        marker == "performance: bounded performance tests (deterministic fakes; scheduled job)"
        for marker in markers
    ), markers

    mutmut = data["tool"]["mutmut"]
    assert tuple(mutmut["source_paths"]) == MUTMUT_SOURCE_PATHS
    assert mutmut["pytest_add_cli_args_test_selection"] == ["tests"]
    for path in mutmut["source_paths"]:
        assert (ROOT / path).is_file(), f"mutmut source_path does not exist: {path}"
