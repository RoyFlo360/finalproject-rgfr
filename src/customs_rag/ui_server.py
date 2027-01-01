"""Static file server for the browser UI that never lets a browser reuse a stale asset.

``python -m http.server`` sends ``Last-Modified`` without ``Cache-Control``; browsers
apply heuristic caching and keep the ES modules they already hold. A fresh
``index.html`` paired with a cached ``app.js`` turned the «Probar ejemplo» switch
into a CSS-only toggle (spec 012). This server answers every response with
``Cache-Control: no-store`` and ignores conditional request headers, so the full
body is always sent.

Run: ``python -m customs_rag.ui_server --port 8501 --directory /srv/app/ui``.
"""

from __future__ import annotations

import argparse
import functools
from collections.abc import Sequence
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from customs_rag.shared.config import REPO_ROOT

DEFAULT_PORT = 8501
DEFAULT_BIND = "0.0.0.0"
DEFAULT_DIRECTORY = REPO_ROOT / "ui"

# Module MIME types must not depend on the host's mime.types file.
MODULE_MIME_TYPES = {
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".svg": "image/svg+xml",
}


class NoStoreRequestHandler(SimpleHTTPRequestHandler):
    """Serve static files with ``Cache-Control: no-store`` and no conditional 304."""

    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, **MODULE_MIME_TYPES}

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def send_head(self):
        # Drop conditional headers so a stale browser copy is replaced, never 304'd.
        for name in ("If-Modified-Since", "If-None-Match"):
            if name in self.headers:
                del self.headers[name]
        return super().send_head()


def make_server(
    directory: str | Path, bind: str = DEFAULT_BIND, port: int = DEFAULT_PORT
) -> ThreadingHTTPServer:
    """Build (but do not start) a no-store static server rooted at ``directory``."""
    handler = functools.partial(NoStoreRequestHandler, directory=str(directory))
    return ThreadingHTTPServer((bind, port), handler)


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments and serve the UI forever."""
    parser = argparse.ArgumentParser(description="Serve the PACA UI with no-store caching.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--bind", default=DEFAULT_BIND)
    parser.add_argument("--directory", default=str(DEFAULT_DIRECTORY))
    args = parser.parse_args(argv)
    server = make_server(args.directory, bind=args.bind, port=args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
