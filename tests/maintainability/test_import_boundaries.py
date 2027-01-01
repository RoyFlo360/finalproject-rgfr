"""Maintainability tests: import direction and no import-time I/O."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "customs_rag"


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def _files(package: str) -> list[Path]:
    return sorted((SRC / package).rglob("*.py"))


def test_shared_does_not_import_api_or_observability() -> None:
    for path in _files("shared"):
        imports = _imports(path)
        forbidden = {m for m in imports if m.startswith("customs_rag.api")}
        # dependencies.py is the composition root: it wires every module (corpus,
        # retrieval, classification adapters) and the observability adapters
        # (usage ledger, metrics, Logfire); the other shared modules stay pure.
        if path.name != "dependencies.py":
            forbidden |= {m for m in imports if m.startswith("customs_rag.observability")}
        assert not forbidden, f"{path.name} imports {sorted(forbidden)}"


def test_observability_does_not_import_api() -> None:
    for path in _files("observability"):
        imports = _imports(path)
        forbidden = {m for m in imports if m.startswith("customs_rag.api")}
        assert not forbidden, f"{path.name} imports {sorted(forbidden)}"


def test_api_only_imports_shared_and_observability_from_the_package() -> None:
    allowed_roots = (
        "customs_rag.shared",
        "customs_rag.observability",
        "customs_rag.api",
        "customs_rag.classification.schemas",
        "customs_rag.corpus.schemas",
    )
    for path in _files("api"):
        for module in _imports(path):
            if module.startswith("customs_rag"):
                assert module.startswith(allowed_roots), f"{path.name} imports {module}"


def test_importing_the_app_factory_performs_no_io(tmp_path: Path) -> None:
    """A fresh interpreter imports the package with no SQLite file created."""
    db_file = tmp_path / "should_not_exist.db"
    code = (
        "import customs_rag.api.main as m, customs_rag.shared.dependencies as d; "
        "assert callable(m.create_app); "
        "assert d._ENGINES == {}"
    )
    env = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "DATABASE_URL": f"sqlite:///{db_file.as_posix()}",
        "PYTHONPATH": str(SRC.parent),
    }
    result = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert not db_file.exists()


def test_no_module_level_engine_or_redis_client() -> None:
    """No module under src/customs_rag calls create_engine or from_url at top level."""
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.Expr, ast.AnnAssign)):
                text = ast.unparse(node)
                assert "create_engine(" not in text or "def " in text, f"{path.name}: {text[:80]}"
                assert ".from_url(" not in text, f"{path.name}: {text[:80]}"
