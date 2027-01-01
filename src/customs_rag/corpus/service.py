"""Ingestion pipeline: extract → clean → normalize → validate → reconcile → chunk → embed → index."""

from __future__ import annotations

import hashlib
import json
import re
import tarfile
import tempfile
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from customs_rag.corpus import chunking
from customs_rag.corpus.adapters import extract_duckdb
from customs_rag.corpus.gir_parser import GirRule, parse_gir_rules
from customs_rag.corpus.normalization import (
    DECIMAL_RATE_KINDS,
    CleanReport,
    clean_chunks,
    clean_text,
    format_code,
    validate_rows,
)
from customs_rag.corpus.ports import ChunkStore, Embedder
from customs_rag.corpus.schemas import (
    ChunkDraft,
    IngestReport,
    SnapshotInfo,
    StageReport,
    UploadedFile,
)
from customs_rag.shared.config import Settings
from customs_rag.shared.exceptions import ValidationFailedError
from customs_rag.shared.text import fold_text

Mode = Literal["replace", "append"]

GIR_ARCHIVE = "official-sources.tar.gz"
GIR_MEMBER = "official-sources/ligie-consolidated.pdf"

_LEVEL_PREFIX_LEN: tuple[tuple[str, int], ...] = (
    ("hs4", 2),
    ("hs6", 4),
    ("fraccion8", 6),
    ("nico10", 8),
)
_TOKEN_RE = re.compile(r"[a-z]{4,}")
STOPWORDS: frozenset[str] = frozenset(
    {
        "para", "con", "del", "que", "una", "uno", "unos", "unas", "por", "las", "los",
        "como", "mas", "más", "sin", "sobre", "entre", "cuando", "donde", "este", "esta",
        "estos", "estas", "otros", "otras", "otro", "otra", "todo", "toda", "todos",
        "todas", "segun", "según", "cual", "cuales", "cuyo", "cuyos", "desde", "hasta",
        "cada", "demas", "demás", "tendra", "tendrá", "tiene", "tienen", "sera", "será",
        "podran", "podrán", "debera", "deberá", "estan", "están", "solo", "sólo",
        "tambien", "también", "siguientes", "siguiente", "respecto", "mediante",
        "disposiciones", "disposicion", "establecidas", "establecido", "salvo", "dicho",
    }
)


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _new_run_id() -> str:
    return f"run_{uuid.uuid4().hex[:16]}"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _extension(filename: str) -> str:
    lowered = (filename or "").lower()
    index = lowered.rfind(".")
    return lowered[index:] if index >= 0 else ""


class _Stages:
    """Runs stages in order and records one ``StageReport`` each, even on failure."""

    def __init__(self) -> None:
        self.reports: list[StageReport] = []

    def run(self, name: str, count_in: int, func: Callable[[], tuple[int, Any]]) -> Any:
        started = time.perf_counter()
        try:
            count_out, value = func()
        except Exception:
            self.reports.append(
                StageReport(
                    stage=name,
                    ok=False,
                    count_in=count_in,
                    count_out=0,
                    duration_ms=(time.perf_counter() - started) * 1000.0,
                )
            )
            raise
        self.reports.append(
            StageReport(
                stage=name,
                ok=True,
                count_in=count_in,
                count_out=count_out,
                duration_ms=(time.perf_counter() - started) * 1000.0,
            )
        )
        return value


class IngestionService:
    """Corpus ingestion over the ``ChunkStore`` and ``Embedder`` ports."""

    def __init__(self, store: ChunkStore, embedder: Embedder, *, settings: Settings) -> None:
        self.store = store
        self.embedder = embedder
        self.settings = settings

    # --- snapshot ---------------------------------------------------------

    def run_snapshot(
        self,
        source: Path,
        *,
        mode: Mode = "replace",
        manifest_path: Path | None = None,
    ) -> IngestReport:
        """Ingest the DuckDB snapshot at ``source``; skip GIR when the archive is absent."""
        started = time.perf_counter()
        source = Path(source)
        run_id = _new_run_id()
        stages = _Stages()
        self.store.create_run(run_id, mode=mode)
        sha = _sha256_file(source)
        active = self.store.active_snapshot()
        if mode == "replace" and active is not None and active.sha256 == sha:
            report = IngestReport(
                run_id=run_id,
                status="unchanged",
                mode=mode,
                snapshot_id=active.id,
                dataset_version=active.dataset_version,
                rows=active.rows_count,
                chunks=active.chunks_count,
                duration_ms=int((time.perf_counter() - started) * 1000),
                stages=stages.reports,
            )
            self._finish_run(run_id, report)
            return report

        created_this_run = mode != "append" or active is None
        snapshot_id = f"snap_{sha[:12]}" if created_this_run else active.id  # type: ignore[union-attr]
        if created_this_run:
            self.store.create_snapshot(
                SnapshotInfo(id=snapshot_id, sha256=sha, state="failed", created_at=_now())
            )
        try:
            return self._run_snapshot_pipeline(
                source=source,
                manifest_path=manifest_path,
                snapshot_id=snapshot_id,
                sha=sha,
                run_id=run_id,
                mode=mode,
                created_this_run=created_this_run,
                stages=stages,
                started=started,
            )
        except Exception as exc:  # noqa: BLE001 - every stage failure becomes a failed report
            if created_this_run:
                self.store.mark_snapshot_failed(snapshot_id)
            report = IngestReport(
                run_id=run_id,
                status="failed",
                mode=mode,
                snapshot_id=snapshot_id if created_this_run else None,
                error=f"{type(exc).__name__}: {exc}",
                duration_ms=int((time.perf_counter() - started) * 1000),
                stages=stages.reports,
            )
            self._finish_run(run_id, report)
            return report

    def _run_snapshot_pipeline(
        self,
        *,
        source: Path,
        manifest_path: Path | None,
        snapshot_id: str,
        sha: str,
        run_id: str,
        mode: Mode,
        created_this_run: bool,
        stages: _Stages,
        started: float,
    ) -> IngestReport:
        data = stages.run(
            "extract", 0, lambda: self._extract_stage(source, manifest_path)
        )
        rows: list[dict[str, Any]] = data["rows"]
        notes: list[dict[str, Any]] = data["notes"]
        noms: list[dict[str, Any]] = data["noms"]
        manifest: dict[str, Any] = data["manifest"]
        gir_rules: list[GirRule] = data["gir_rules"]
        gir_sha: str | None = data["gir_sha"]

        raw_chunks = self._build_raw_chunks(rows, notes, noms, gir_rules, snapshot_id, gir_sha)
        clean_report: CleanReport = stages.run(
            "clean", len(raw_chunks), lambda: self._clean_stage(raw_chunks)
        )
        normalized_rows: list[dict[str, Any]] = stages.run(
            "normalize", len(rows), lambda: self._normalize_rows(rows)
        )
        node_ids = {f"chunk_node_{row['code']}" for row in normalized_rows}
        other_chunks = [c for c in clean_report.valid if c.id not in node_ids]
        node_chunks = chunking.build_node_chunks(normalized_rows, snapshot_id)

        stages.run("validate", len(normalized_rows), lambda: self._validate_stage(normalized_rows))
        stages.run("reconcile", len(normalized_rows), lambda: self._reconcile_stage(normalized_rows))
        chunks: list[ChunkDraft] = stages.run(
            "chunk", 0, lambda: self._chunk_stage(node_chunks + other_chunks)
        )
        documents = chunking.build_documents(chunks)
        stages.run("embed", len(chunks), lambda: self._embed_stage(chunks))
        stages.run(
            "index",
            len(documents),
            lambda: self._index_stage(
                snapshot_id=snapshot_id,
                sha=sha,
                mode=mode,
                created_this_run=created_this_run,
                documents=documents,
                chunks=chunks,
                normalized_rows=normalized_rows,
                notes=notes,
                noms=noms,
                gir_rules=gir_rules,
                manifest=manifest,
            ),
        )
        dataset_version = manifest.get("dataset_version") or _first(rows, "dataset_version")
        report = IngestReport(
            run_id=run_id,
            status="completed",
            mode=mode,
            snapshot_id=snapshot_id,
            dataset_version=str(dataset_version) if dataset_version is not None else None,
            rows=len(normalized_rows),
            chunks=len(chunks),
            quarantined=len(clean_report.quarantined),
            discarded=len(clean_report.discarded),
            duration_ms=int((time.perf_counter() - started) * 1000),
            stages=stages.reports,
        )
        self._finish_run(run_id, report)
        return report

    def _extract_stage(self, source: Path, manifest_path: Path | None) -> tuple[int, dict[str, Any]]:
        extracted = self._extract(source, manifest_path)
        total = len(extracted["rows"]) + len(extracted["notes"]) + len(extracted["noms"]) + len(
            extracted["gir_rules"]
        )
        return total, extracted

    def _extract(self, source: Path, manifest_path: Path | None) -> dict[str, Any]:
        data = extract_duckdb.read_snapshot(source)
        manifest: dict[str, Any] = dict(getattr(data, "manifest", None) or {})
        if manifest_path is not None:
            loaded = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                manifest = loaded
        gir_rules, gir_sha = self._extract_gir(source)
        return {
            "rows": list(data.rows),
            "notes": list(data.notes),
            "noms": list(data.noms),
            "sources": list(data.sources),
            "manifest": manifest,
            "gir_rules": gir_rules,
            "gir_sha": gir_sha,
        }

    @staticmethod
    def _extract_gir(source: Path) -> tuple[list[GirRule], str | None]:
        archive = source.parent / GIR_ARCHIVE
        if not archive.is_file():
            return [], None
        payload: bytes | None = None
        try:
            with tarfile.open(archive, "r:gz") as tar:
                member = tar.extractfile(GIR_MEMBER)
                if member is not None:
                    payload = member.read()
        except (tarfile.TarError, KeyError, OSError):
            return [], None
        if payload is None:
            return [], None
        with tempfile.TemporaryDirectory(prefix="customs_gir_") as tmp:
            target = Path(tmp) / "ligie-consolidated.pdf"
            target.write_bytes(payload)
            try:
                rules = parse_gir_rules(target)
            except ValueError:
                return [], None
        return rules, _sha256_bytes(payload)

    @staticmethod
    def _build_raw_chunks(
        rows: list[dict[str, Any]],
        notes: list[dict[str, Any]],
        noms: list[dict[str, Any]],
        gir_rules: list[GirRule],
        snapshot_id: str,
        gir_sha: str | None,
    ) -> list[ChunkDraft]:
        chunks = chunking.build_node_chunks(rows, snapshot_id)
        chunks.extend(chunking.build_note_chunks(notes, snapshot_id))
        chunks.extend(chunking.build_nom_chunks(noms, snapshot_id))
        if gir_rules:
            chunks.extend(chunking.build_gir_chunks(gir_rules, snapshot_id, gir_sha or ""))
        return chunks

    @staticmethod
    def _clean_stage(chunks: list[ChunkDraft]) -> tuple[int, CleanReport]:
        report = clean_chunks(chunks)
        return len(report.valid), report

    @staticmethod
    def _normalize_rows(rows: list[dict[str, Any]]) -> tuple[int, list[dict[str, Any]]]:
        normalized = [IngestionService._normalize_row(row) for row in rows]
        return len(normalized), normalized

    @staticmethod
    def _normalize_row(row: dict[str, Any]) -> dict[str, Any]:
        normalized = dict(row)
        code = str(normalized.get("code") or "")
        normalized["code"] = code
        try:
            normalized["formatted_code"] = format_code(code)
        except ValueError:
            normalized["formatted_code"] = normalized.get("formatted_code")
        normalized["description"] = clean_text(normalized.get("description"))
        for prefix in ("igi", "ige"):
            kind = normalized.get(f"{prefix}_kind")
            value = normalized.get(f"{prefix}_value")
            if kind not in DECIMAL_RATE_KINDS:
                normalized[f"{prefix}_value"] = None
            elif value is not None:
                try:
                    normalized[f"{prefix}_value"] = float(value)
                except (TypeError, ValueError):
                    normalized[f"{prefix}_value"] = None
        return normalized

    @staticmethod
    def _validate_stage(rows: list[dict[str, Any]]) -> tuple[int, int]:
        errors = validate_rows(rows)
        if errors:
            raise ValidationFailedError("; ".join(errors[:5]))
        return len(rows), 0

    @staticmethod
    def _reconcile_stage(rows: list[dict[str, Any]]) -> tuple[int, int]:
        codes = {str(row.get("code")) for row in rows}
        missing: list[str] = []
        for row in rows:
            code = str(row.get("code") or "")
            level = row.get("level")
            for wanted_level, prefix_len in _LEVEL_PREFIX_LEN:
                if level != wanted_level:
                    continue
                parent = code[:prefix_len]
                if parent not in codes:
                    missing.append(f"{code} missing parent {parent}")
        if missing:
            raise ValidationFailedError("unresolved parents: " + "; ".join(missing[:5]))
        return len(rows), 0

    @staticmethod
    def _chunk_stage(chunks: list[ChunkDraft]) -> tuple[int, list[ChunkDraft]]:
        return len(chunks), chunks

    def _embed_stage(self, chunks: list[ChunkDraft]) -> tuple[int, int]:
        batch_size = max(1, int(self.settings.EMBEDDING_BATCH_SIZE))
        for start in range(0, len(chunks), batch_size):
            batch = chunks[start : start + batch_size]
            vectors = self.embedder.embed([chunk.text for chunk in batch])
            if len(vectors) != len(batch):
                raise ValidationFailedError("embedder returned the wrong number of vectors")
            for chunk, vector in zip(batch, vectors, strict=True):
                chunk.embedding = vector
        return len(chunks), len(chunks)

    def _index_stage(
        self,
        *,
        snapshot_id: str,
        sha: str,
        mode: Mode,
        created_this_run: bool,
        documents: list[Any],
        chunks: list[ChunkDraft],
        normalized_rows: list[dict[str, Any]],
        notes: list[dict[str, Any]],
        noms: list[dict[str, Any]],
        gir_rules: list[GirRule],
        manifest: dict[str, Any],
    ) -> tuple[int, int]:
        if mode == "append" and not created_this_run:
            docs_count, chunks_count = self.store.append_chunks(documents, chunks)
            tokens = self._lexicon_tokens(normalized_rows, notes, noms, chunks) | set(
                self.store.lexicon() if hasattr(self.store, "lexicon") else set()
            )
        else:
            schema_version = manifest.get("schema_version")
            info = SnapshotInfo(
                id=snapshot_id,
                dataset_version=(
                    str(manifest.get("dataset_version"))
                    if manifest.get("dataset_version") is not None
                    else _first_str(normalized_rows, "dataset_version")
                ),
                schema_version=(
                    str(schema_version)
                    if schema_version is not None
                    else _first_str(normalized_rows, "schema_version")
                ),
                effective_as_of=(
                    str(manifest.get("effective_as_of"))
                    if manifest.get("effective_as_of") is not None
                    else None
                ),
                sha256=sha,
                state="failed",
                rows_count=len(normalized_rows),
                chunks_count=len(chunks),
                manifest={
                    **manifest,
                    "notes": len(notes),
                    "nom": len(noms),
                    "gir": len(gir_rules),
                },
                created_at=_now(),
            )
            self.store.create_snapshot(info)
            docs_count, chunks_count = self.store.replace_chunks(snapshot_id, documents, chunks)
            self.store.swap_active(snapshot_id)
            tokens = self._lexicon_tokens(normalized_rows, notes, noms, chunks)
        self.store.rebuild_lexicon(snapshot_id, tokens)
        return docs_count, chunks_count

    @staticmethod
    def _lexicon_tokens(
        rows: list[dict[str, Any]],
        notes: list[dict[str, Any]],
        noms: list[dict[str, Any]],
        chunks: list[ChunkDraft],
    ) -> set[str]:
        texts: list[str] = [str(row.get("description") or "") for row in rows]
        texts.extend(str(note.get("text") or "") for note in notes)
        texts.extend(str(nom.get("scope") or "") for nom in noms)
        for chunk in chunks:
            if chunk.metadata.get("kind") == "uploaded_doc":
                texts.append(chunk.text)
            else:
                texts.append(str(chunk.metadata.get("description") or ""))
        tokens: set[str] = set()
        for text in texts:
            for token in _TOKEN_RE.findall(fold_text(text)):
                if len(token) >= 4 and token not in STOPWORDS:
                    tokens.add(token)
        return tokens

    # --- uploads ----------------------------------------------------------

    def run_upload(self, files: list[UploadedFile], *, mode: Mode = "append") -> IngestReport:
        """Validate, extract, chunk, embed and index uploaded documents."""
        validated = self._validate_uploads(files)
        if any(_extension(f.filename) == ".duckdb" for f in validated):
            duckdb_file = next(f for f in validated if _extension(f.filename) == ".duckdb")
            with tempfile.TemporaryDirectory(prefix="customs_upload_") as tmp:
                path = Path(tmp) / "upload.duckdb"
                path.write_bytes(duckdb_file.content)
                return self.run_snapshot(path, mode=mode)

        started = time.perf_counter()
        run_id = _new_run_id()
        stages = _Stages()
        self.store.create_run(run_id, mode=mode)
        active = self.store.active_snapshot()
        combined_sha = _sha256_bytes(b"".join(f.content for f in validated))
        created_this_run = mode != "append" or active is None
        snapshot_id = f"snap_{combined_sha[:12]}" if created_this_run else active.id  # type: ignore[union-attr]
        if created_this_run:
            self.store.create_snapshot(
                SnapshotInfo(id=snapshot_id, sha256=combined_sha, state="failed", created_at=_now())
            )
        try:
            extracted: list[tuple[str, str, str]] = stages.run(
                "extract",
                len(validated),
                lambda: self._extract_uploads_stage(validated),
            )
            raw_chunks: list[ChunkDraft] = []
            for filename, sha, text in extracted:
                raw_chunks.extend(chunking.build_upload_chunks(filename, text, sha, snapshot_id))
            clean_report: CleanReport = stages.run(
                "clean", len(raw_chunks), lambda: self._clean_stage(raw_chunks)
            )
            chunks = clean_report.valid
            stages.run("normalize", len(chunks), lambda: (len(chunks), None))
            stages.run("validate", len(chunks), lambda: (len(chunks), None))
            stages.run(
                "reconcile", len(chunks), lambda: (len({c.document_id for c in chunks}), None)
            )
            documents = chunking.build_documents(chunks)
            stages.run("chunk", len(documents), lambda: (len(chunks), None))
            stages.run("embed", len(chunks), lambda: self._embed_stage(chunks))
            stages.run(
                "index",
                len(documents),
                lambda: self._upload_index(
                    snapshot_id=snapshot_id,
                    mode=mode,
                    created_this_run=created_this_run,
                    documents=documents,
                    chunks=chunks,
                ),
            )
            report = IngestReport(
                run_id=run_id,
                status="completed",
                mode=mode,
                snapshot_id=snapshot_id,
                dataset_version=active.dataset_version if active is not None else None,
                rows=len(validated),
                chunks=len(chunks),
                quarantined=len(clean_report.quarantined),
                discarded=len(clean_report.discarded),
                duration_ms=int((time.perf_counter() - started) * 1000),
                stages=stages.reports,
            )
            self._finish_run(run_id, report)
            return report
        except Exception as exc:  # noqa: BLE001 - every stage failure becomes a failed report
            if created_this_run:
                self.store.mark_snapshot_failed(snapshot_id)
            report = IngestReport(
                run_id=run_id,
                status="failed",
                mode=mode,
                snapshot_id=snapshot_id if created_this_run else None,
                error=f"{type(exc).__name__}: {exc}",
                duration_ms=int((time.perf_counter() - started) * 1000),
                stages=stages.reports,
            )
            self._finish_run(run_id, report)
            return report

    def _upload_index(
        self,
        *,
        snapshot_id: str,
        mode: Mode,
        created_this_run: bool,
        documents: list[Any],
        chunks: list[ChunkDraft],
    ) -> tuple[int, int]:
        if mode == "append" and not created_this_run:
            docs_count, chunks_count = self.store.append_chunks(documents, chunks)
            tokens = self._lexicon_tokens([], [], [], chunks) | set(
                self.store.lexicon() if hasattr(self.store, "lexicon") else set()
            )
        else:
            self.store.replace_chunks(snapshot_id, documents, chunks)
            self.store.swap_active(snapshot_id)
            docs_count, chunks_count = len(documents), len(chunks)
            tokens = self._lexicon_tokens([], [], [], chunks)
        self.store.rebuild_lexicon(snapshot_id, tokens)
        return docs_count, chunks_count

    def _validate_uploads(self, files: list[UploadedFile]) -> list[UploadedFile]:
        if not files:
            raise ValidationFailedError("no files uploaded")
        allowed = self.settings.allowed_extensions
        max_bytes = int(self.settings.INGEST_MAX_FILE_MB) * 1024 * 1024
        for upload in files:
            filename = upload.filename or ""
            ext = _extension(filename)
            unsafe_name = "/" in filename or "\\" in filename or ".." in filename
            if not filename or ext not in allowed or unsafe_name:
                raise ValidationFailedError(f"unsupported file: {filename!r}")
            if len(upload.content) > max_bytes:
                raise ValidationFailedError(f"file too large: {filename!r}")
        return list(files)

    @staticmethod
    def _extract_uploads_stage(
        files: list[UploadedFile],
    ) -> tuple[int, list[tuple[str, str, str]]]:
        extracted: list[tuple[str, str, str]] = []
        for upload in files:
            text = _extract_text(_extension(upload.filename), upload.content)
            extracted.append((upload.filename, _sha256_bytes(upload.content), text))
        return len(extracted), extracted

    def _finish_run(self, run_id: str, report: IngestReport) -> None:
        self.store.set_run(
            run_id,
            status=report.status,
            snapshot_id=report.snapshot_id,
            rows=report.rows,
            chunks=report.chunks,
            stages=[stage.model_dump() for stage in report.stages],
            report=report.model_dump(),
            error=report.error,
            duration_ms=report.duration_ms,
        )


def _first(rows: list[dict[str, Any]], key: str) -> Any:
    for row in rows:
        value = row.get(key)
        if value not in (None, ""):
            return value
    return None


def _first_str(rows: list[dict[str, Any]], key: str) -> str | None:
    value = _first(rows, key)
    return str(value) if value is not None else None


def _html_to_text(html: str) -> str:
    from html.parser import HTMLParser

    parts: list[str] = []

    class _Handler(HTMLParser):
        def handle_data(self, data: str) -> None:
            text = data.strip()
            if text:
                parts.append(text)

    parser = _Handler(convert_charrefs=True)
    parser.feed(html)
    parser.close()
    return "\n".join(parts)


def _extract_text(ext: str, content: bytes) -> str:
    if ext == ".pdf":
        from io import BytesIO

        from pypdf import PdfReader

        reader = PdfReader(BytesIO(content))
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
        return "\n\n".join(page for page in pages if page)
    if ext in {".html", ".htm"}:
        return _html_to_text(content.decode("utf-8", errors="replace"))
    if ext == ".docx":
        from io import BytesIO

        from docx import Document

        document = Document(BytesIO(content))
        return "\n\n".join(p.text.strip() for p in document.paragraphs if p.text.strip())
    if ext in {".xlsx", ".xlsm"}:
        from io import BytesIO

        from openpyxl import load_workbook

        workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
        lines: list[str] = []
        for sheet in workbook.worksheets:
            lines.append(f"# {sheet.title}")
            for row in sheet.iter_rows(values_only=True):
                cells = [str(cell).strip() for cell in row if cell not in (None, "")]
                if cells:
                    lines.append(" | ".join(cells))
        workbook.close()
        return "\n".join(lines)
    if ext == ".json":
        try:
            parsed = json.loads(content.decode("utf-8", errors="replace"))
            return json.dumps(parsed, ensure_ascii=False, indent=2)
        except ValueError:
            return content.decode("utf-8", errors="replace")
    return content.decode("utf-8", errors="replace")
