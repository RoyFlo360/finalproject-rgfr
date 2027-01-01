"""Liveness and readiness probes.

``GET /v1/health`` is liveness: it touches no dependency (no DB, no Redis, no LLM).
``GET /v1/health/ready`` is readiness: it runs the injected database and Redis
probes with a short timeout and returns 503 when one fails. Never calls an LLM.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel

from customs_rag.shared.config import Settings, get_settings
from customs_rag.shared.dependencies import Probe, get_database_probe, get_redis_probe

router = APIRouter(prefix="/v1", tags=["health"])


class LivenessResponse(BaseModel):
    status: str
    version: str
    environment: str


class CheckResult(BaseModel):
    ok: bool
    detail: str


class ReadinessResponse(BaseModel):
    status: str
    checks: dict[str, CheckResult]


@router.get("/health", response_model=LivenessResponse)
async def liveness(
    settings: Annotated[Settings, Depends(get_settings)],
) -> LivenessResponse:
    """Liveness: the process is up. Touches no dependency."""
    return LivenessResponse(
        status="healthy",
        version=settings.APP_VERSION,
        environment=settings.APP_ENV,
    )


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse, "description": "A hard dependency is down"}},
)
async def readiness(
    response: Response,
    database_probe: Annotated[Probe, Depends(get_database_probe)],
    redis_probe: Annotated[Probe, Depends(get_redis_probe)],
) -> ReadinessResponse:
    """Readiness: hard dependencies answer. 503 when one is down."""
    db_ok, db_detail = await database_probe()
    redis_ok, redis_detail = await redis_probe()
    ready = db_ok and redis_ok
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(
        status="ready" if ready else "not_ready",
        checks={
            "database": CheckResult(ok=db_ok, detail=db_detail),
            "redis": CheckResult(ok=redis_ok, detail=redis_detail),
        },
    )
