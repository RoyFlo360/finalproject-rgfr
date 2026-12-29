"""The UI static server (``customs_rag.ui_server``) never lets a browser reuse a stale module.

The «Probar ejemplo» bug (spec 012) came from ``python -m http.server`` sending no
``Cache-Control``: the browser kept the old ``app.js`` and paired it with a fresh
``index.html``. These tests pin ``Cache-Control: no-store`` and full-body answers
to conditional requests. Loopback only, hermetic.
"""

from __future__ import annotations

import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from email.utils import formatdate
from pathlib import Path

import pytest
import yaml

from customs_rag.ui_server import make_server

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE = REPO_ROOT / "docker-compose.yml"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
APP_JS = b"export const x = 1;\n"
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"></svg>'


@pytest.fixture()
def ui_site(tmp_path: Path) -> Path:
    (tmp_path / "index.html").write_bytes(b"<!DOCTYPE html><title>x</title>")
    (tmp_path / "app.js").write_bytes(APP_JS)
    (tmp_path / "paca-logo.svg").write_bytes(SVG)
    return tmp_path


@pytest.fixture()
def base_url(ui_site: Path) -> Iterator[str]:
    server = make_server(ui_site, bind="127.0.0.1", port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _get(url: str, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
    request = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, dict(response.headers.items()), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers.items()), error.read()


@pytest.mark.parametrize("path", ["/", "/index.html", "/app.js"])
def test_every_response_is_cache_control_no_store(base_url: str, path: str) -> None:
    status, headers, _ = _get(base_url + path)
    assert status == 200
    lowered = {key.lower(): value for key, value in headers.items()}
    assert lowered.get("cache-control") == "no-store", headers


def test_javascript_is_served_with_a_module_mime_type(base_url: str) -> None:
    status, headers, body = _get(base_url + "/app.js")
    assert status == 200
    lowered = {key.lower(): value for key, value in headers.items()}
    assert lowered.get("content-type", "").startswith("text/javascript")
    assert body == APP_JS


def test_svg_logo_is_served_with_svg_mime_and_no_store(base_url: str) -> None:
    status, headers, body = _get(base_url + "/paca-logo.svg")
    assert status == 200
    lowered = {key.lower(): value for key, value in headers.items()}
    assert lowered.get("content-type", "").startswith("image/svg+xml")
    assert lowered.get("cache-control") == "no-store"
    assert body == SVG


def test_conditional_request_still_returns_the_full_body(base_url: str) -> None:
    """A browser holding an old copy must be refreshed, never told 304 Not Modified."""
    future = formatdate(usegmt=True)
    status, headers, body = _get(
        base_url + "/app.js", headers={"If-Modified-Since": future, "If-None-Match": '"stale"'}
    )
    assert status == 200, status
    assert body == APP_JS
    lowered = {key.lower(): value for key, value in headers.items()}
    assert lowered.get("cache-control") == "no-store"


def test_missing_asset_is_404_and_still_no_store(base_url: str) -> None:
    status, headers, _ = _get(base_url + "/missing.js")
    assert status == 404
    lowered = {key.lower(): value for key, value in headers.items()}
    assert lowered.get("cache-control") == "no-store"


def test_root_serves_index_html(base_url: str) -> None:
    status, _, body = _get(base_url + "/")
    assert status == 200
    assert b"<!DOCTYPE html>" in body


def test_compose_web_service_uses_the_no_store_server() -> None:
    services = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]
    command = str(services["web"]["command"])
    assert "customs_rag.ui_server" in command
    assert "http.server" not in command


def test_ci_ui_smoke_serves_the_ui_with_the_no_store_server() -> None:
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    runs = "\n".join(str(step.get("run", "")) for step in workflow["jobs"]["ui-smoke"]["steps"])
    assert "customs_rag.ui_server" in runs
    assert "http.server" not in runs
