"""Product name PACA: constants, UI markup, stylesheet header and OpenAPI metadata."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from customs_rag import PRODUCT_DISPLAY_NAME, PRODUCT_FULL_NAME, PRODUCT_NAME
from customs_rag.api.main import create_app
from customs_rag.shared import product
from tests.conftest import build_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = REPO_ROOT / "ui" / "index.html"
APP_CSS = REPO_ROOT / "ui" / "app.css"


def test_product_constants_values() -> None:
    assert product.PRODUCT_NAME == "PACA"
    assert product.PRODUCT_FULL_NAME == "Product Analysis & Classification Agent"
    assert product.PRODUCT_DISPLAY_NAME == "PACA — Product Analysis & Classification Agent"


def test_package_root_reexports_the_product_name() -> None:
    assert PRODUCT_NAME == "PACA"
    assert PRODUCT_FULL_NAME == "Product Analysis & Classification Agent"
    assert PRODUCT_DISPLAY_NAME == "PACA — Product Analysis & Classification Agent"


def test_ui_title_and_brand_lockup_show_paca() -> None:
    html = INDEX_HTML.read_text(encoding="utf-8")
    assert "<title>PACA — Product Analysis &amp; Classification Agent</title>" in html or (
        "<title>PACA — Product Analysis & Classification Agent</title>" in html
    )
    assert 'class="brand-mark"' in html
    assert 'src="./paca-emblem.svg"' in html
    assert '<div class="brand-title">PACA</div>' in html
    assert "Product Analysis &amp; Classification Agent" in html


def test_ui_uses_the_vector_logo_assets() -> None:
    html = INDEX_HTML.read_text(encoding="utf-8")
    assert 'rel="icon" href="./paca-favicon.svg"' in html
    assert (REPO_ROOT / "ui" / "paca-logo.svg").is_file()
    assert (REPO_ROOT / "ui" / "paca-emblem.svg").is_file()
    assert (REPO_ROOT / "ui" / "paca-favicon.svg").is_file()


def test_home_empty_state_shows_the_paca_logo() -> None:
    app_js = (REPO_ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    assert 'class="chat-empty-logo"' in app_js
    assert 'src="./paca-logo.svg"' in app_js


def test_old_product_name_is_gone_from_the_ui() -> None:
    html = INDEX_HTML.read_text(encoding="utf-8")
    assert "Estación de Clasificación" not in html
    assert "RGFR" not in html


def test_stylesheet_header_names_paca() -> None:
    css = APP_CSS.read_text(encoding="utf-8")
    assert "PACA — Product Analysis & Classification Agent" in css.splitlines()[0]


def test_openapi_title_and_description_name_paca() -> None:
    app = create_app(build_settings())
    with TestClient(app) as client:
        info = client.get("/openapi.json").json()["info"]
    assert info["title"] == PRODUCT_DISPLAY_NAME
    assert "PACA" in info["description"]
    assert PRODUCT_FULL_NAME in info["description"]
