"""Read the arancel-mx DuckDB snapshot into plain dicts (lazy ``duckdb`` import)."""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any


@dataclass
class SnapshotData:
    """Rows, notes, NOM requirements, source documents and manifest of a snapshot."""

    rows: list[dict[str, Any]] = field(default_factory=list)
    notes: list[dict[str, Any]] = field(default_factory=list)
    noms: list[dict[str, Any]] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)
    manifest: dict[str, Any] = field(default_factory=dict)


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    return value


def _fetch(con: Any, sql: str) -> list[dict[str, Any]]:
    cursor = con.execute(sql)
    columns = [description[0] for description in cursor.description]
    return [
        {column: _plain(value) for column, value in zip(columns, row, strict=True)}
        for row in cursor.fetchall()
    ]


def _enrich(items: list[dict[str, Any]], sources: dict[str, dict[str, Any]]) -> None:
    for item in items:
        source = sources.get(str(item.get("source_document_id") or ""))
        if not source:
            continue
        item.setdefault("source_authority", source.get("authority"))
        item.setdefault("source_url", source.get("source_url"))
        item.setdefault("source_sha256", source.get("sha256"))
        item.setdefault("source_title", source.get("title"))


def read_snapshot(duckdb_path: Path) -> SnapshotData:
    """Read the snapshot views read-only and attach ``manifest.json`` when present."""
    import duckdb

    path = Path(duckdb_path)
    con = duckdb.connect(str(path), read_only=True)
    try:
        rows = _fetch(con, "SELECT * FROM arancel_mx WHERE is_current ORDER BY code")
        notes = _fetch(
            con,
            "SELECT * FROM arancel_mx_national_notes "
            "ORDER BY chapter, note_number, national_note_id",
        )
        noms = _fetch(
            con, "SELECT * FROM arancel_mx_nom_requirements ORDER BY nom_requirement_id"
        )
        sources = _fetch(con, "SELECT * FROM source_document ORDER BY source_document_id")
    finally:
        con.close()

    by_source = {
        str(source.get("source_document_id")): source
        for source in sources
        if source.get("source_document_id")
    }
    for row in rows:
        source = by_source.get(str(row.get("primary_source_document_id") or ""))
        row.setdefault("source_document_id", row.get("primary_source_document_id"))
        row.setdefault("source_authority", row.get("primary_source_authority"))
        row.setdefault("source_url", row.get("primary_source_url"))
        if source:
            row.setdefault("source_sha256", source.get("sha256"))
            row.setdefault("source_title", source.get("title"))
            if not row.get("source_authority"):
                row["source_authority"] = source.get("authority")
            if not row.get("source_url"):
                row["source_url"] = source.get("source_url")
        for key in ("source_sha256", "source_title"):
            row.setdefault(key, None)
    _enrich(notes, by_source)
    _enrich(noms, by_source)

    manifest: dict[str, Any] = {}
    manifest_file = path.parent / "manifest.json"
    if manifest_file.is_file():
        try:
            loaded = json.loads(manifest_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                manifest = loaded
        except (OSError, ValueError):
            manifest = {}
    return SnapshotData(
        rows=rows, notes=notes, noms=noms, sources=sources, manifest=manifest
    )
