"""Maintainability tests: import direction and lazy provider imports for M2+ modules.

AST-only: no module under ``src/customs_rag`` is imported, so the checks run
before the code exists and activate file by file as modules land. Files that do
not exist yet are skipped. ``if TYPE_CHECKING:`` blocks are ignored by the
direction rules (type-only imports are erased at runtime and build no
dependency); the import-time call rule still inspects the whole module body.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[2] / "src"
SRC = SRC_ROOT / "customs_rag"

AI_FACING_MODULES: tuple[str, ...] = (
    "classification/scope_gate.py",
    "classification/confidence.py",
    "classification/query_processing.py",
    "classification/guardrails.py",
    "classification/agent.py",
    "classification/tools.py",
    "classification/fakes.py",
)

PROVIDER_MODULES: tuple[str, ...] = ("litellm", "openai")


def _files(package: str) -> list[Path]:
    root = SRC / package
    if not root.is_dir():
        return []
    return sorted(root.rglob("*.py"))


def _display(path: Path) -> str:
    return str(path.relative_to(SRC)).replace("\\", "/")


def _is_type_checking_guard(test: ast.expr) -> bool:
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    if isinstance(test, ast.Attribute):
        return test.attr == "TYPE_CHECKING"
    return False


def _resolve_relative(node: ast.ImportFrom, path: Path) -> str:
    module = node.module or ""
    if node.level == 0:
        return module
    parts = list(path.relative_to(SRC_ROOT).with_suffix("").parts)
    package = parts[:-1]
    base = package[: len(package) - (node.level - 1)]
    if module:
        base = [*base, *module.split(".")]
    return ".".join(base)


class _ImportCollector(ast.NodeVisitor):
    """Collect imported modules; alias names are added so ``from pkg import mod`` resolves."""

    def __init__(
        self, path: Path, *, include_type_checking: bool, include_function_bodies: bool
    ) -> None:
        self.path = path
        self.include_type_checking = include_type_checking
        self.include_function_bodies = include_function_bodies
        self.modules: set[str] = set()

    def visit_If(self, node: ast.If) -> None:
        if not self.include_type_checking and _is_type_checking_guard(node.test):
            for statement in node.orelse:
                self.visit(statement)
            return
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        if self.include_function_bodies:
            self.generic_visit(node)
            return
        for decorator in node.decorator_list:
            self.visit(decorator)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Import(self, node: ast.Import) -> None:
        self.modules.update(alias.name for alias in node.names)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        resolved = _resolve_relative(node, self.path)
        if not resolved:
            return
        self.modules.add(resolved)
        self.modules.update(
            f"{resolved}.{alias.name}" for alias in node.names if alias.name != "*"
        )


def _imports(path: Path) -> set[str]:
    """Every import in the file, lazy ones included; ``TYPE_CHECKING`` blocks ignored."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    collector = _ImportCollector(
        path, include_type_checking=False, include_function_bodies=True
    )
    collector.visit(tree)
    return collector.modules


def _module_level_imports(path: Path) -> set[str]:
    """Imports evaluated at module import time (function bodies excluded)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    collector = _ImportCollector(
        path, include_type_checking=False, include_function_bodies=False
    )
    collector.visit(tree)
    return collector.modules


def _matches(module: str, prefixes: tuple[str, ...]) -> bool:
    return any(module == prefix or module.startswith(prefix + ".") for prefix in prefixes)


def _assert_no_imports(package: str, forbidden: tuple[str, ...]) -> None:
    violations: list[str] = []
    for path in _files(package):
        bad = sorted(module for module in _imports(path) if _matches(module, forbidden))
        if bad:
            violations.append(f"{_display(path)}: {', '.join(bad)}")
    assert not violations, f"{package}/ imports forbidden modules: " + "; ".join(violations)


def test_retrieval_does_not_import_corpus_internals_classification_or_api() -> None:
    _assert_no_imports(
        "retrieval",
        (
            "customs_rag.corpus.service",
            "customs_rag.corpus.adapters",
            "customs_rag.classification",
            "customs_rag.api",
        ),
    )


def test_classification_does_not_import_retrieval_internals_corpus_internals_or_api() -> None:
    _assert_no_imports(
        "classification",
        (
            "customs_rag.retrieval.adapters",
            "customs_rag.retrieval.service",
            "customs_rag.corpus.service",
            "customs_rag.corpus.adapters",
            "customs_rag.api",
        ),
    )


def test_corpus_does_not_import_retrieval_classification_or_api() -> None:
    _assert_no_imports(
        "corpus",
        (
            "customs_rag.retrieval",
            "customs_rag.classification",
            "customs_rag.api",
        ),
    )


def test_shared_and_observability_do_not_import_api() -> None:
    _assert_no_imports("shared", ("customs_rag.api",))
    _assert_no_imports("observability", ("customs_rag.api",))


def test_api_does_not_import_adapter_modules() -> None:
    violations: list[str] = []
    for path in _files("api"):
        bad = sorted(
            module
            for module in _imports(path)
            if module.startswith("customs_rag.") and "adapters" in module.split(".")
        )
        if bad:
            violations.append(f"{_display(path)}: {', '.join(bad)}")
    assert not violations, "api/ imports adapter modules directly: " + "; ".join(violations)


class _TopLevelCallCollector(ast.NodeVisitor):
    """Calls evaluated at import time: module and class bodies, not function bodies."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        for expression in [*node.decorator_list, *node.args.defaults]:
            self.visit(expression)
        for default in node.args.kw_defaults:
            if default is not None:
                self.visit(default)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node: ast.Lambda) -> None:
        return

    def visit_Call(self, node: ast.Call) -> None:
        self.calls.append(ast.unparse(node.func))
        self.generic_visit(node)


def _is_forbidden_import_time_call(func_text: str) -> bool:
    last = func_text.rsplit(".", 1)[-1]
    if last in {"create_engine", "OpenAI"}:
        return True
    return func_text == "litellm.completion" or func_text.endswith(".litellm.completion")


def test_no_module_calls_create_engine_or_a_provider_client_at_import_time() -> None:
    violations: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        collector = _TopLevelCallCollector()
        collector.visit(tree)
        bad = sorted(
            {call for call in collector.calls if _is_forbidden_import_time_call(call)}
        )
        if bad:
            violations.append(f"{_display(path)}: {', '.join(bad)}")
    assert not violations, (
        "import-time engine/provider client calls (must be lazy, inside functions): "
        + "; ".join(violations)
    )


def test_ai_facing_modules_do_not_import_llm_sdks_at_module_level() -> None:
    violations: list[str] = []
    for relative in AI_FACING_MODULES:
        path = SRC / relative
        if not path.is_file():
            continue
        bad = sorted(
            module
            for module in _module_level_imports(path)
            if _matches(module, PROVIDER_MODULES)
        )
        if bad:
            violations.append(f"{relative}: {', '.join(bad)}")
    assert not violations, (
        "module-level litellm/openai imports in AI-facing modules: " + "; ".join(violations)
    )
