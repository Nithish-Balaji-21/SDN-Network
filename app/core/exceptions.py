"""Domain exceptions and centralized FastAPI error handlers."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


class NetPulseError(Exception):
    """Base exception for all NetPulse domain errors."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    error_code: str = "internal_error"

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class ResourceNotFoundError(NetPulseError):
    status_code = status.HTTP_404_NOT_FOUND
    error_code = "not_found"


class ModelNotReadyError(NetPulseError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    error_code = "model_not_ready"


class AuthenticationError(NetPulseError):
    status_code = status.HTTP_401_UNAUTHORIZED
    error_code = "unauthorized"


class DomainValidationError(NetPulseError):
    status_code = 422
    error_code = "validation_error"


def _error_payload(
    error_code: str,
    message: str,
    request_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "error": {
            "code": error_code,
            "message": message,
            "request_id": request_id,
            "details": details or {},
        }
    }


def register_exception_handlers(app: FastAPI) -> None:
    """Attach centralized exception handlers to the FastAPI application."""

    @app.exception_handler(NetPulseError)
    async def handle_domain_error(request: Request, exc: NetPulseError) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        logger.warning(
            "Domain error [%s]: %s (request_id=%s)", exc.error_code, exc.message, request_id
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(exc.error_code, exc.message, request_id, exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        return JSONResponse(
            status_code=422,
            content=_error_payload(
                "request_validation_error",
                "Invalid request payload or parameters",
                request_id,
                {"errors": exc.errors()},
            ),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        logger.exception("Unhandled exception (request_id=%s)", request_id, exc_info=exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_error_payload(
                "internal_server_error",
                "An unexpected internal error occurred",
                request_id,
            ),
        )
