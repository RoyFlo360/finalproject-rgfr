"""Runs the vanilla-JS presentation tests (ui/answer-view.js) with node --test.

Hermetic: no network, no browser. Skips when ``node`` is not on PATH.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="node is not installed on PATH")
@pytest.mark.parametrize(
    "name", ["answer_view.test.mjs", "rerank_view.test.mjs"]
)
def test_presentation_helpers(name: str) -> None:
    proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [NODE, "--test", str(REPO_ROOT / "tests" / "ui" / "js" / name)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr


@pytest.mark.skipif(NODE is None, reason="node is not installed on PATH")
@pytest.mark.parametrize("name", ["app.js", "api.js", "answer-view.js", "rerank-view.js"])
def test_ui_modules_parse(name: str) -> None:
    proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [NODE, "--check", str(REPO_ROOT / "ui" / name)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
