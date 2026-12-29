"""Export reviewed requests as golden-set candidates (spec 020).

Joins ``review_decisions`` with ``request_log`` (migration 0004 adds
``request_log.query_text`` / ``result_code``), writes the candidate cases to
``evals/review_candidates.json`` (or ``--output``) and, with ``--merge``,
appends the cases whose ids are not yet present to ``evals/golden_set.json``.

The summary printed to stdout carries **counts only** (and the output path):
query text is never logged or printed. No provider call, no network.

Run: ``uv run python scripts/export_review_cases.py [--output PATH] [--merge]``
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = REPO_ROOT / "evals" / "review_candidates.json"
GOLDEN_SET_PATH = REPO_ROOT / "evals" / "golden_set.json"


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Export reviewed requests as golden-set candidates (spec 020). "
            "Prints counts only; never query text."
        )
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="SQLAlchemy URL; defaults to Settings.DATABASE_URL.",
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT),
        help=f"candidate JSON path (default {DEFAULT_OUTPUT.name}).",
    )
    parser.add_argument(
        "--merge",
        action="store_true",
        help="append new case ids to evals/golden_set.json.",
    )
    return parser.parse_args(argv)


def _database_url(explicit: str | None) -> str:
    if explicit:
        return explicit
    from customs_rag.shared.config import get_settings

    return get_settings().DATABASE_URL


def _existing_golden_ids(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    payload = json.loads(path.read_text(encoding="utf-8"))
    cases = payload.get("cases") if isinstance(payload, dict) else None
    if not isinstance(cases, list):
        return set()
    return {
        case["id"]
        for case in cases
        if isinstance(case, dict) and isinstance(case.get("id"), str)
    }


def _write_cases(path: Path, cases: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"cases": cases}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))

    from sqlalchemy import create_engine

    from evals.review_feedback import collect_review_cases, merge_review_cases

    output_path = Path(args.output)
    golden_path: Path = GOLDEN_SET_PATH
    existing_ids = _existing_golden_ids(golden_path)

    engine = create_engine(_database_url(args.database_url))
    try:
        cases = collect_review_cases(engine, existing_ids=existing_ids)
    finally:
        engine.dispose()

    _write_cases(output_path, cases)
    merged = merge_review_cases(golden_path, cases) if args.merge else 0

    summary: dict[str, object] = {
        "exported": len(cases),
        "output": str(output_path),
        "merge": bool(args.merge),
        "merged": merged,
        "already_in_golden_set": len(existing_ids),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
