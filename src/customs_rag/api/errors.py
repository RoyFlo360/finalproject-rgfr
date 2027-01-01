"""Error handlers: every error response carries ``{"error": {"code", "message", ...}}``."""

from __future__ import annotations

from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from customs_rag.api.agent_trace import mark_error
from customs_rag.shared.exceptions import (
    DependencyUnavailableError,
    EmbedderError,
    LLMUnavailableError,
    NotFoundError,
    OutOfScopeError,
    QueryTooShortError,
    RetrievalUnavailableError,
    ValidationFailedError,
)

log = structlog.get_logger()

OUT_OF_SCOPE_MESSAGE = (
    "Solo se aceptan consultas de clasificación de mercancías. "
    "Describe el producto que quieres clasificar."
)
SHORT_QUERY_MESSAGE = "La consulta debe tener al menos 10 caracteres."


class ApiError(Exception):
    """HTTP-layer error raised by routers when no domain exception fits."""

    def __init__(self, status_code: int, code: str, message: str, **extra: Any) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        self.extra = extra
        super().__init__(message)


def _error(status_code: int, code: str, message: str, **extra: Any) -> JSONResponse:
    body: dict[str, Any] = {"code": code, "message": message}
    body.update(extra)
    return JSONResponse(status_code=status_code, content={"error": body})


def register_error_handlers(app: FastAPI) -> None:
    """Register every domain and protocol error handler on ``app``."""

    @app.exception_handler(QueryTooShortError)
    async def _query_too_short(request: Request, exc: QueryTooShortError) -> JSONResponse:
        mark_error(request, "query_too_short")
        return _error(422, "query_too_short", SHORT_QUERY_MESSAGE, min_chars=exc.min_chars)

    @app.exception_handler(OutOfScopeError)
    async def _out_of_scope(request: Request, exc: OutOfScopeError) -> JSONResponse:
        mark_error(request, "out_of_scope")
        return _error(422, "out_of_scope", OUT_OF_SCOPE_MESSAGE)

    @app.exception_handler(NotFoundError)
    async def _not_found(request: Request, exc: NotFoundError) -> JSONResponse:
        mark_error(request, "not_found")
        return _error(404, "not_found", "Recurso no encontrado.")

    @app.exception_handler(DependencyUnavailableError)
    @app.exception_handler(RetrievalUnavailableError)
    @app.exception_handler(EmbedderError)
    async def _dependency_unavailable(request: Request, exc: Exception) -> JSONResponse:
        mark_error(request, "dependency_unavailable")
        return _error(503, "dependency_unavailable", "Un servicio requerido no está disponible.")

    @app.exception_handler(LLMUnavailableError)
    async def _llm_unavailable(request: Request, exc: LLMUnavailableError) -> JSONResponse:
        mark_error(request, "llm_unavailable")
        return _error(503, "llm_unavailable", "El modelo de lenguaje no está disponible.")

    @app.exception_handler(ValidationFailedError)
    async def _validation_failed(request: Request, exc: ValidationFailedError) -> JSONResponse:
        mark_error(request, "validation_error")
        return _error(422, "validation_error", "Petición inválida.")

    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError) -> JSONResponse:
        mark_error(request, exc.code)
        return _error(exc.status_code, exc.code, exc.message, **exc.extra)

    @app.exception_handler(RequestValidationError)
    async def _request_validation(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        mark_error(request, "validation_error")
        details = []
        for item in exc.errors():
            loc = [part if isinstance(part, (str, int)) else str(part)
                   for part in (item.get("loc") or ())]
            details.append({"loc": loc, "msg": str(item.get("msg") or "")})
        return _error(422, "validation_error", "Petición inválida.", details=details)

    @app.exception_handler(StarletteHTTPException)
    async def _http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return _error(404, "not_found", "Recurso no encontrado.")
        if exc.status_code == 405:
            return _error(405, "method_not_allowed", "Método no permitido.")
        return _error(exc.status_code, "http_error", "Error en la petición.")

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        # Never log the exception message: a DB or parser error can embed user
        # input (query text) or a connection string (never-logged list).
        log.error("unhandled_error", error_type=type(exc).__name__)
        mark_error(request, "internal_error")
        return _error(500, "internal_error", "Error interno.")
