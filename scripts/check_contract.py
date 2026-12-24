"""Assert that every route the UI consumes exists in the API's OpenAPI schema.

Reads ``docs/contract/ui-consumed-routes.json`` (``{"routes": [{"method", "path"}]}``)
and checks each method+path pair against ``create_app().openapi()["paths"]``.
Standard library only; no server, no network, no database. ``create_app`` does
not touch any dependency at construction time.

Exit code 0 when every route is declared, 1 when any route is missing or the
contract file is malformed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = REPO_ROOT / "docs" / "contract" / "ui-consumed-routes.json"

HTTP_METHODS = ("get", "post", "put", "patch", "delete")


def _load_contract(path: Path) -> list[tuple[str, str]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        routes = payload.get("routes")
    elif isinstance(payload, list):
        routes = payload
    else:
        routes = None
    if not isinstance(routes, list) or not routes:
        raise ValueError("contract must contain a non-empty 'routes' list")

    pairs: list[tuple[str, str]] = []
    for index, entry in enumerate(routes):
        if not isinstance(entry, dict):
            raise ValueError(f"route #{index} is not an object")
        method = entry.get("method")
        route_path = entry.get("path")
        if not isinstance(method, str) or not isinstance(route_path, str):
            raise ValueError(f"route #{index} must declare string 'method' and 'path'")
        method = method.strip().lower()
        if method not in HTTP_METHODS:
            raise ValueError(f"route #{index} has unsupported method {method!r}")
        if not route_path.startswith("/"):
            raise ValueError(f"route #{index} path must start with '/': {route_path!r}")
        pairs.append((method, route_path))
    return pairs


def _build_openapi_paths() -> dict[str, set[str]]:
    if str(REPO_ROOT / "src") not in sys.path and (REPO_ROOT / "src").is_dir():
        sys.path.insert(0, str(REPO_ROOT / "src"))
    from customs_rag.api.main import create_app
    from customs_rag.shared.config import Settings

    app = create_app(Settings(_env_file=None, LLM_FAKE=True))
    schema = app.openapi()
    paths: dict[str, set[str]] = {}
    for route_path, operations in schema.get("paths", {}).items():
        paths[route_path] = {method.lower() for method in operations if method.lower() in HTTP_METHODS}
    return paths


def main() -> int:
    if not CONTRACT_PATH.is_file():
        print(f"ERROR: contract file not found: {CONTRACT_PATH}")
        return 1
    try:
        routes = _load_contract(CONTRACT_PATH)
    except (ValueError, json.JSONDecodeError, OSError) as exc:
        print(f"ERROR: invalid contract file {CONTRACT_PATH}: {exc}")
        return 1

    try:
        openapi_paths = _build_openapi_paths()
    except Exception as exc:  # noqa: BLE001 - report any import/app construction failure
        print(f"ERROR: could not build the OpenAPI schema: {type(exc).__name__}: {exc}")
        return 1

    missing: list[str] = []
    for method, route_path in routes:
        declared = openapi_paths.get(route_path)
        if declared is None:
            missing.append(f"{method.upper()} {route_path} (path not declared)")
        elif method not in declared:
            missing.append(f"{method.upper()} {route_path} (method not declared; has {sorted(declared)})")

    if missing:
        print(f"MISSING {len(missing)} of {len(routes)} UI-consumed routes:")
        for item in missing:
            print(f"  - {item}")
        return 1

    print(f"OK: all {len(routes)} UI-consumed routes are declared in the OpenAPI schema.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
