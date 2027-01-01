"""Structlog setup: JSON in production, human-readable in development."""

from __future__ import annotations

import logging

import structlog

from customs_rag.shared.config import Settings, get_settings


def configure_logging(settings: Settings | None = None) -> None:
    """Configure structlog once. Safe to call at app startup, not at import."""
    resolved = settings or get_settings()
    level = getattr(logging, resolved.LOG_LEVEL, logging.INFO)
    logging.basicConfig(level=level, format="%(message)s")
    renderer = (
        structlog.processors.JSONRenderer()
        if resolved.APP_ENV == "production"
        else structlog.dev.ConsoleRenderer()
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=False,
    )
