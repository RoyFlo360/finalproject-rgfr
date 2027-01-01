"""Jinja2 prompt loader: prompts/<use_case>/<version>/<role>.j2 with StrictUndefined.

Templates are loaded lazily and cached; no import-time file reads.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from jinja2 import Environment, StrictUndefined, Template

PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts"


class PromptNotFoundError(FileNotFoundError):
    """The prompt file does not exist."""


@lru_cache
def _environment() -> Environment:
    return Environment(
        undefined=StrictUndefined,
        autoescape=False,
        keep_trailing_newline=True,
    )


@lru_cache
def _template(use_case: str, version: str, role: str, prompts_dir: str) -> Template:
    path = Path(prompts_dir) / use_case / version / f"{role}.j2"
    if not path.is_file():
        raise PromptNotFoundError(f"prompt not found: {use_case}/{version}/{role}.j2")
    return _environment().from_string(path.read_text(encoding="utf-8"))


def render(
    use_case: str,
    version: str,
    role: str,
    *,
    prompts_dir: Path | None = None,
    **context: object,
) -> str:
    """Render one prompt file. A missing variable raises (StrictUndefined)."""
    directory = str(prompts_dir or PROMPTS_DIR)
    return _template(use_case, version, role, directory).render(**context)


def prompt_version(use_case: str, version: str) -> str:
    """Version label echoed in responses, e.g. ``classify-v1``."""
    return f"{use_case}-{version}"
