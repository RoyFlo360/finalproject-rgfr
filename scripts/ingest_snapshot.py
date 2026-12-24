"""Run one snapshot ingestion against the configured Postgres corpus.

Usage:
    uv run python scripts/ingest_snapshot.py [--source PATH] [--mode replace|append]

Reads Settings from the environment / repo-root .env (DATABASE_URL, OPENAI_API_KEY,
EMBEDDING_*). Real embeddings are produced by OpenAI ``text-embedding-3-small``;
this script is the only place that spends embedding money outside the API.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from customs_rag.corpus.adapters.embedder_openai import OpenAIEmbedder
from customs_rag.corpus.adapters.extract_duckdb import SnapshotData, read_snapshot
from customs_rag.corpus.adapters.store_postgres import PostgresChunkStore
from customs_rag.corpus.service import IngestionService
from customs_rag.shared.config import REPO_ROOT, Settings, get_settings
from customs_rag.shared.dependencies import get_engine


def _source(settings: Settings, override: str | None) -> Path:
    if override:
        return Path(override).resolve()
    candidate = Path(settings.SNAPSHOT_PATH)
    if not candidate.is_absolute():
        candidate = (REPO_ROOT / candidate).resolve()
    return candidate / "arancel_mx.duckdb"


def _safe_database(url: str) -> str:
    """Database label with any credentials removed (never print a password)."""
    from sqlalchemy.engine import make_url

    try:
        parsed = make_url(url)
        return f"{parsed.drivername}://{parsed.host or ''}:{parsed.port or ''}/{parsed.database or ''}"
    except Exception:  # noqa: BLE001 - a malformed URL is still redacted
        return "<unparsable-database-url>"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest the arancel-mx snapshot into Postgres.")
    parser.add_argument("--source", default=None, help="path to arancel_mx.duckdb")
    parser.add_argument("--mode", choices=("replace", "append"), default="replace")
    parser.add_argument("--dry-run", action="store_true", help="count chunks without calling OpenAI")
    args = parser.parse_args(argv)

    settings = get_settings()
    source = _source(settings, args.source)
    if not source.is_file():
        print(f"[ingest] snapshot not found: {source}", file=sys.stderr)
        return 2
    print(f"[ingest] source={source} mode={args.mode} database={_safe_database(settings.DATABASE_URL)}")

    if args.dry_run:
        data: SnapshotData = read_snapshot(source)
        print(
            f"[ingest] dry-run rows={len(data.rows)} notes={len(data.notes)} "
            f"noms={len(data.noms)} sources={len(data.sources)}"
        )
        return 0

    store = PostgresChunkStore(get_engine())
    embedder = OpenAIEmbedder(
        settings.OPENAI_API_KEY,
        settings.EMBEDDING_MODEL,
        settings.EMBEDDING_DIMENSIONS,
        settings.EMBEDDING_BATCH_SIZE,
    )
    service = IngestionService(store, embedder, settings=settings)
    report = service.run_snapshot(source, mode=args.mode)
    print(report.model_dump_json(indent=2))
    return 0 if report.status in ("completed", "unchanged") else 1


if __name__ == "__main__":
    raise SystemExit(main())
