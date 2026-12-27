"""Runs the vanilla-JS preference tests (ui/prefs.js) and pins the UI markup.

Hermetic: no network, no browser. Skipped when ``node`` is not on PATH.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
NODE = shutil.which("node")
INDEX_HTML = REPO_ROOT / "ui" / "index.html"


@pytest.mark.skipif(NODE is None, reason="node is not installed on PATH")
def test_prefs_model_helpers() -> None:
    proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [NODE, "--test", str(REPO_ROOT / "tests" / "ui" / "js" / "prefs.test.mjs")],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr


@pytest.mark.skipif(NODE is None, reason="node is not installed on PATH")
def test_prefs_module_parses() -> None:
    proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [NODE, "--check", str(REPO_ROOT / "ui" / "prefs.js")],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr


def test_demo_chips_are_hidden_by_default_in_markup() -> None:
    html = INDEX_HTML.read_text(encoding="utf-8")
    match = re.search(r'<div class="demo-chips"[^>]*>', html)
    assert match, "demo chips container missing"
    assert "data-demo-chips" in match.group(0)
    assert "hidden" in match.group(0)


def test_preferences_toggle_exists_and_is_off_by_default() -> None:
    html = INDEX_HTML.read_text(encoding="utf-8")
    match = re.search(r'<input[^>]*data-toggle-demo-chips[^>]*>', html)
    assert match, "show-demo-chips toggle missing"
    assert "checked" not in match.group(0)
    assert "Mostrar «Probar ejemplo»" in html
