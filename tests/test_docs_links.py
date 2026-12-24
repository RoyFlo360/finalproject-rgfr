"""Structural checks for the documentation layer.

Standard library plus pytest: no network, no application imports, no settings.
Proves that paths referenced from `docs/` and `rules/` exist, that each folder's
README indexes its own files, and that every numbered spec is linked from
`docs/decisions.md`. The planned-path allow-list holds paths that are documented
as not yet built; an entry is removed when the file lands.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
DOC_FOLDERS = ("docs", "rules")
DOCS_DIR = REPO_ROOT / "docs"
SPECS_DIR = REPO_ROOT / "specs"

#: Paths written in docs/rules as PLANNED and deliberately not present yet.
#: Remove an entry in the same change that adds the file.
PLANNED_PATHS = {
    "docs/chunking.md",
    "docs/data-flows.md",
    "docs/data-model.md",
    "docs/glossary.md",
    "docs/observability.md",
    "docs/pipeline.md",
    "docs/retrieval.md",
    "docs/technologies.md",
    "docs/migration.md",
    "rules/api.md",
    "rules/chunking.md",
    "rules/pipeline.md",
    "rules/retrieval.md",
    "rules/security.md",
    "rules/qa.md",
    "rules/closeout.md",
    "scripts/check_contract.py",
    "shared/prompt_loader.py",
    "official-sources/ligie-consolidated.pdf",
    "rules/data.md",
}

MARKDOWN_LINK_RE = re.compile(r"(?<!!)\[[^\]\n]*\]\(([^)\n]+)\)")
INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
FENCED_BLOCK_RE = re.compile(r"```.*?```", re.DOTALL)

EXTERNAL_PREFIXES = ("http://", "https://", "mailto:", "tel:", "#", "//", "/")

KNOWN_EXTENSIONS = {
    ".py", ".md", ".json", ".j2", ".toml", ".yml", ".yaml", ".txt", ".csv",
    ".pdf", ".docx", ".ini", ".cfg", ".lock", ".feature", ".html",
}


def _markdown_files() -> list[Path]:
    files: list[Path] = []
    for folder in DOC_FOLDERS:
        root = REPO_ROOT / folder
        if root.is_dir():
            files.extend(sorted(root.rglob("*.md")))
    return files


def _display(path: Path) -> str:
    return str(path.relative_to(REPO_ROOT)).replace("\\", "/")


def _strip_fenced_blocks(text: str) -> str:
    return FENCED_BLOCK_RE.sub("", text)


def _clean_link_target(raw: str) -> str | None:
    target = raw.strip()
    if not target:
        return None
    parts = target.split()
    if len(parts) > 1 and parts[1][:1] in {'"', "'"}:
        target = parts[0]
    if target.startswith(EXTERNAL_PREFIXES) or "://" in target:
        return None
    target = target.split("#", 1)[0].split("?", 1)[0].strip()
    if not target:
        return None
    target = unquote(target)
    if any(char in target for char in '<>{}*|"\\'):
        return None
    return target


def _looks_like_repo_path(token: str) -> bool:
    token = token.strip()
    if not token or "/" not in token:
        return False
    if any(char.isspace() for char in token):
        return False
    if token.startswith(EXTERNAL_PREFIXES) or "://" in token:
        return False
    if any(char in token for char in '<>{}*|`"\'\\'):
        return False
    if "::" in token:
        token = token.split("::", 1)[0]
    return Path(token).suffix.lower() in KNOWN_EXTENSIONS


def _link_targets(text: str) -> list[str]:
    body = _strip_fenced_blocks(text)
    found: list[str] = []
    for raw in MARKDOWN_LINK_RE.findall(body):
        cleaned = _clean_link_target(raw)
        if cleaned is not None:
            found.append(cleaned)
    return found


def _inline_paths(text: str) -> list[str]:
    body = _strip_fenced_blocks(text)
    found: list[str] = []
    for raw in INLINE_CODE_RE.findall(body):
        token = raw.strip()
        if not _looks_like_repo_path(token):
            continue
        found.append(token.split("::", 1)[0])
    return found


def _is_planned(path: Path) -> bool:
    """True when ``path`` is listed as planned, or inside a planned tree."""
    relative = _display(path)
    return relative in PLANNED_PATHS or any(
        relative.startswith(planned + "/") for planned in PLANNED_PATHS
    )


def _targets(from_file: Path, text: str) -> list[Path]:
    resolved = [(from_file.parent / target).resolve() for target in _link_targets(text)]
    resolved += [(REPO_ROOT / target).resolve() for target in _inline_paths(text)]
    return resolved


@pytest.mark.parametrize("folder", DOC_FOLDERS)
def test_folder_exists_and_has_markdown(folder: str) -> None:
    root = REPO_ROOT / folder
    assert root.is_dir(), f"{folder}/ does not exist"
    assert sorted(root.rglob("*.md")), f"{folder}/ contains no Markdown files"
    assert (root / "README.md").is_file(), f"{folder}/README.md is missing"


@pytest.mark.parametrize("md_file", _markdown_files(), ids=_display)
def test_referenced_paths_exist(md_file: Path) -> None:
    text = md_file.read_text(encoding="utf-8")
    broken = [
        path for path in _targets(md_file, text) if not path.exists() and not _is_planned(path)
    ]
    assert not broken, (
        f"{_display(md_file)} references {len(broken)} path(s) that do not exist: "
        + ", ".join(sorted({_display(path) for path in broken}))
    )


def test_planned_paths_do_not_exist_yet() -> None:
    """A planned path that exists must be removed from the allow-list."""
    present = sorted(planned for planned in PLANNED_PATHS if (REPO_ROOT / planned).exists())
    assert not present, "remove from PLANNED_PATHS: " + ", ".join(present)


@pytest.mark.parametrize("folder", DOC_FOLDERS)
def test_folder_readme_links_every_file(folder: str) -> None:
    root = REPO_ROOT / folder
    readme = root / "README.md"
    assert readme.is_file(), f"{folder}/README.md is missing"
    text = _strip_fenced_blocks(readme.read_text(encoding="utf-8"))
    linked: set[Path] = set()
    for raw in MARKDOWN_LINK_RE.findall(text):
        cleaned = _clean_link_target(raw)
        if cleaned is not None:
            linked.add((readme.parent / cleaned).resolve())
    missing = [
        _display(path)
        for path in sorted(root.rglob("*.md"))
        if not (path.parent == root and path.name == "README.md")
        and path.resolve() not in linked
    ]
    assert not missing, f"{folder}/README.md does not link: " + ", ".join(missing)


def test_every_spec_is_indexed_in_decisions() -> None:
    decisions = DOCS_DIR / "decisions.md"
    assert decisions.is_file(), "docs/decisions.md is missing"
    text = _strip_fenced_blocks(decisions.read_text(encoding="utf-8"))
    linked: set[Path] = set()
    for raw in MARKDOWN_LINK_RE.findall(text):
        cleaned = _clean_link_target(raw)
        if cleaned is not None:
            linked.add((decisions.parent / cleaned).resolve())
    specs = sorted(SPECS_DIR.glob("[0-9][0-9][0-9]-*.md"))
    assert specs, "specs/ contains no numbered spec files"
    missing = [_display(spec) for spec in specs if spec.resolve() not in linked]
    assert not missing, "docs/decisions.md does not link to these spec files: " + ", ".join(missing)
