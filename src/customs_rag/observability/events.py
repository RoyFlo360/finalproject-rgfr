"""Structured observability events. Never logs query text."""

from __future__ import annotations

from typing import Any

import structlog


def emit(stage: str, **fields: Any) -> None:
    """Emit one ``stage_done`` event. Callers pass only non-sensitive fields."""
    structlog.get_logger().info("stage_done", stage=stage, **fields)
