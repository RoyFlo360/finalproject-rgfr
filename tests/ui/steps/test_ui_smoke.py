"""Playwright smoke for the JS web UI: the page loads and the tablist has two tabs.

Marked ``ui``: skipped unless ``PLAYWRIGHT_UI=1`` (see ``tests/conftest.py``).
Also skips when the server at ``UI_BASE_URL`` (default ``http://localhost:8501``)
is unreachable or Playwright is not installed. The UI owner keeps the full
Gherkin steps; this file is only the smoke gate.
"""

from __future__ import annotations

import os
import socket
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlparse

import pytest

pytestmark = pytest.mark.ui

DEFAULT_UI_BASE_URL = "http://localhost:8501"


def _base_url() -> str:
    return os.environ.get("UI_BASE_URL", DEFAULT_UI_BASE_URL).rstrip("/")


def _is_reachable(url: str) -> bool:
    parsed = urlparse(url)
    host = parsed.hostname or "localhost"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


@pytest.fixture(scope="module")
def browser_page() -> Iterator[Any]:
    base_url = _base_url()
    if not _is_reachable(base_url):
        pytest.skip(f"UI server is not reachable at {base_url}")
    sync_api = pytest.importorskip("playwright.sync_api")
    try:
        playwright = sync_api.sync_playwright().start()
    except Exception as exc:  # noqa: BLE001 - environment specific
        pytest.skip(f"playwright could not start: {type(exc).__name__}")
    try:
        try:
            browser = playwright.chromium.launch()
        except Exception as exc:  # noqa: BLE001 - browser binaries missing
            pytest.skip(f"playwright chromium is unavailable: {type(exc).__name__}")
        page = browser.new_page()
        page.goto(base_url, wait_until="domcontentloaded")
        yield page
        browser.close()
    finally:
        playwright.stop()


def test_ui_page_loads(browser_page: Any) -> None:
    title = browser_page.title().strip()
    assert title
    assert "PACA" in title


def test_main_tablist_has_two_tabs(browser_page: Any) -> None:
    browser_page.wait_for_selector('[role="tablist"]', timeout=5000)
    tablist = browser_page.get_by_role("tablist").first
    tabs = tablist.get_by_role("tab")
    assert tabs.count() == 2
    labels = [tabs.nth(index).inner_text().strip() for index in range(tabs.count())]
    assert "Customs Helper" in labels[0]
    assert "Admin Panel" in labels[1]
