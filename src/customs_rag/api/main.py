"""Application factory: middleware, CORS and routers.

``create_app()`` is the only entry point; nothing reads settings or touches a
dependency at import time.
"""

from __future__ import annotations

import secrets

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

from customs_rag.api.routers.health import router as health_router
from customs_rag.observability.logging import configure_logging
from customs_rag.shared.config import Settings, get_settings

log = structlog.get_logger()


class CorrelationMiddleware(BaseHTTPMiddleware):
    """Assign ``request_id`` and ``trace_id`` per request and echo them as headers."""

    async def dispatch(self, request: Request, call_next):
        request_id = f"req_{secrets.token_hex(8)}"
        trace_id = f"tr_{secrets.token_hex(8)}"
        request.state.request_id = request_id
        request.state.trace_id = trace_id
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id, trace_id=trace_id)
        response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        response.headers["X-Trace-Id"] = trace_id
        return response


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the FastAPI application.

    ``settings`` defaults to ``get_settings()``; tests pass an explicit instance.
    """
    settings = settings or get_settings()
    configure_logging(settings)

    app = FastAPI(
        title="customs-rag",
        version=settings.APP_VERSION,
        description=(
            "Mexican customs classification RAG. Decision support for human review; "
            "never a legal determination."
        ),
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["content-type", "idempotency-key"],
    )
    app.add_middleware(CorrelationMiddleware)

    app.include_router(health_router)
    return app
