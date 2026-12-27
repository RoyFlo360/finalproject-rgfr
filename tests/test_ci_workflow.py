"""Pins the CI pipeline graph (.github/workflows/ci.yml) as data.

Reads the workflow as YAML; no network, no Docker. The graph the change asks
for: lint gates everything; the image builds in parallel with the hermetic
regression suite as soon as lint passes; backend smoke and headless UI smoke
run in parallel after regression; the final gate promotes the image only when
every test job succeeded.
"""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _on(workflow: dict) -> dict:
    # YAML 1.1 parses the bare key `on` as boolean True.
    return workflow.get("on") or workflow.get(True) or {}


def _needs(job: dict) -> set[str]:
    needs = job.get("needs", [])
    if isinstance(needs, str):
        return {needs}
    return set(needs)


def _steps(job: dict) -> list[dict]:
    return list(job.get("steps", []))


def _step_by_uses(job: dict, prefix: str) -> dict | None:
    for step in _steps(job):
        if str(step.get("uses", "")).startswith(prefix):
            return step
    return None


def _run_text(job: dict) -> str:
    return "\n".join(str(step.get("run", "")) for step in _steps(job))


def test_workflow_is_valid_yaml_with_the_expected_jobs() -> None:
    jobs = _workflow()["jobs"]
    assert {"lint", "image", "regression", "smoke", "ui-smoke", "image-verified"} <= set(jobs)


def test_lint_gates_everything_and_has_no_dependency() -> None:
    lint = _workflow()["jobs"]["lint"]
    assert not _needs(lint)
    assert "ruff check" in _run_text(lint)


def test_image_builds_in_parallel_with_regression_after_lint() -> None:
    jobs = _workflow()["jobs"]
    assert _needs(jobs["image"]) == {"lint"}
    assert _needs(jobs["regression"]) == {"lint"}
    runs = _run_text(jobs["regression"])
    assert "pytest -q" in runs
    assert "-m smoke" not in runs


def test_smoke_and_ui_smoke_run_in_parallel_after_regression() -> None:
    jobs = _workflow()["jobs"]
    assert _needs(jobs["smoke"]) == {"regression"}
    assert _needs(jobs["ui-smoke"]) == {"regression"}
    runs = _run_text(jobs["smoke"])
    assert "-m smoke" in runs
    assert "tests/test_docs_links.py" in runs
    assert "scripts/check_contract.py" in runs


def test_every_push_builds_an_immutable_image_tagged_with_the_commit_sha() -> None:
    image = _workflow()["jobs"]["image"]
    build = _step_by_uses(image, "docker/build-push-action")
    assert build is not None, "image job must use docker/build-push-action"
    tags = str(build["with"]["tags"])
    assert "github.sha" in tags and ":sha-" in tags
    assert build["with"].get("push") is True
    assert image.get("permissions", {}).get("packages") == "write"
    assert "docker compose config --quiet" in _run_text(image)


def test_ui_smoke_runs_headless_chromium_with_the_ui_smoke_marker() -> None:
    ui = _workflow()["jobs"]["ui-smoke"]
    runs = _run_text(ui)
    assert "playwright install" in runs and "chromium" in runs
    env = ui.get("env", {})
    assert str(env.get("PLAYWRIGHT_UI")) == "1"
    assert "pytest -q -m ui" in runs


def test_final_gate_needs_every_test_job_and_promotes_the_verified_image() -> None:
    gate = _workflow()["jobs"]["image-verified"]
    assert _needs(gate) == {"image", "regression", "smoke", "ui-smoke"}
    runs = _run_text(gate)
    assert "imagetools create" in runs
    assert ":verified" in runs
    assert "github.sha" in runs


def test_actions_use_the_node24_majors() -> None:
    """The Node 20 deprecation warnings (2026-12-27) came from the pinned action majors."""
    workflow = _workflow()
    uses = [
        str(step.get("uses", ""))
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
        if step.get("uses")
    ]
    pinned = {
        "actions/checkout": "v7",
        "astral-sh/setup-uv": "v10.4.2",
        "docker/setup-buildx-action": "v4",
        "docker/login-action": "v4",
        "docker/build-push-action": "v7",
    }
    for action, major in pinned.items():
        matching = [item for item in uses if item.startswith(action + "@")]
        assert matching, f"{action} is not used"
        assert all(item == f"{action}@{major}" for item in matching), matching


def test_concurrency_cancels_in_progress_and_top_level_permissions_are_read_only() -> None:
    workflow = _workflow()
    assert workflow["concurrency"]["cancel-in-progress"] is True
    assert workflow["permissions"] == {"contents": "read"}
    triggers = _on(workflow)
    assert "pull_request" in triggers
    assert "workflow_dispatch" in triggers
