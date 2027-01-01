"""Application factory: middleware, CORS, routers and error handlers."""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

from customs_rag.api.agent_trace import AgentTraceMiddleware
from customs_rag.api.errors import register_error_handlers
from customs_rag.api.routers import (
    chunks,
    classify,
    conversations,
    health,
    ingest,
    metrics,
    rerank,
    reviews,
    snapshot,
    trace,
    usage,
)
from customs_rag.observability.logfire import configure_logfire
from customs_rag.observability.logging import configure_logging
from customs_rag.shared.config import Settings, get_settings
from customs_rag.shared.product import PRODUCT_DISPLAY_NAME, PRODUCT_FULL_NAME, PRODUCT_NAME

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


async def _auto_ingest(settings: Settings) -> None:
    """Ingest the snapshot on first start when none is active; failures are logged only."""
    from customs_rag.shared.dependencies import get_corpus_reader, get_ingestion_service

    try:
        source = Path(settings.SNAPSHOT_PATH) / "arancel_mx.duckdb"
        if not source.is_file():
            return
        reader = get_corpus_reader()
        active = await asyncio.to_thread(reader.active_snapshot_id)
        if active is not None:
            return
        service = get_ingestion_service()
        await asyncio.to_thread(service.run_snapshot, source, mode="replace")
    except Exception as exc:  # noqa: BLE001 - startup ingest must never crash the app
        log.warning("auto_ingest_failed", error_type=type(exc).__name__)


async def _prefetch_reranker(settings: Settings) -> None:
    """Warm the cross-encoder at startup so the first request does not download it (spec 027)."""
    from customs_rag.shared.dependencies import get_reranker

    try:
        reranker = get_reranker()
        prefetch = getattr(reranker, "prefetch", None)
        if prefetch is not None:
            await asyncio.to_thread(prefetch)
    except Exception as exc:  # noqa: BLE001 - startup prefetch must never crash the app
        log.warning("reranker_prefetch_failed", error_type=type(exc).__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the FastAPI application.

    ``settings`` defaults to ``get_settings()``; tests pass an explicit instance.
    """
    settings = settings or get_settings()
    configure_logging(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        task: asyncio.Task[None] | None = None
        if settings.AUTO_INGEST_ON_START:
            task = asyncio.create_task(_auto_ingest(settings))
        rerank_task: asyncio.Task[None] | None = None
        if settings.RERANK_ENABLED and not settings.LLM_FAKE:
            rerank_task = asyncio.create_task(_prefetch_reranker(settings))
        try:
            yield
        finally:
            if task is not None and not task.done():
                task.cancel()
            if rerank_task is not None and not rerank_task.done():
                rerank_task.cancel()

    app = FastAPI(
        title=PRODUCT_DISPLAY_NAME,
        version=settings.APP_VERSION,
        description=(
            f"{PRODUCT_NAME} ({PRODUCT_FULL_NAME}). Mexican customs classification RAG. "
            "Decision support for human review; never a legal determination."
        ),
        lifespan=lifespan,
    )
    app.state.settings = settings
    configure_logfire(settings, app=app)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["content-type", "idempotency-key"],
    )
    # Added before CorrelationMiddleware so it runs inside it: the trace log
    # needs the request_id / trace_id that CorrelationMiddleware assigns.
    app.add_middleware(AgentTraceMiddleware)
    app.add_middleware(CorrelationMiddleware)

    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(classify.router)
    app.include_router(conversations.router)
    app.include_router(ingest.router)
    app.include_router(reviews.router)
    app.include_router(trace.router)
    app.include_router(chunks.router)
    app.include_router(snapshot.router)
    app.include_router(usage.router)
    app.include_router(metrics.router)
    app.include_router(rerank.router)
    return app
