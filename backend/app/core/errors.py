"""Application error model and FastAPI exception handlers.

Every error surfaces through the single envelope documented in ``docs/API.md``::

    { "error": { "code": "...", "message": "...", "request_id": "...", "details": {...} } }
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import ORJSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_logger

logger = get_logger("errors")


class AppError(Exception):
    """Base class for all expected, client-facing errors."""

    status_code: int = status.HTTP_400_BAD_REQUEST
    code: str = "bad_request"

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.message = message or self.__doc__ or "An error occurred"
        if code:
            self.code = code
        if status_code:
            self.status_code = status_code
        self.details = details or {}
        super().__init__(self.message)


class ValidationAppError(AppError):
    """The request payload failed validation."""

    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    code = "validation_error"


class AuthenticationError(AppError):
    """Authentication is required or the credentials are invalid."""

    status_code = status.HTTP_401_UNAUTHORIZED
    code = "unauthenticated"


class PermissionDeniedError(AppError):
    """The caller lacks the required permission or scope."""

    status_code = status.HTTP_403_FORBIDDEN
    code = "permission_denied"


class NotFoundError(AppError):
    """The requested resource does not exist (or is not visible to this tenant)."""

    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"


class ConflictError(AppError):
    """The request conflicts with the current state of the resource."""

    status_code = status.HTTP_409_CONFLICT
    code = "conflict"


class RateLimitedError(AppError):
    """Too many requests."""

    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "rate_limited"


class QuotaExceededError(AppError):
    """A plan limit or usage quota has been exceeded."""

    status_code = status.HTTP_402_PAYMENT_REQUIRED
    code = "quota_exceeded"


class BridgeUnavailableError(AppError):
    """The WhatsApp bridge could not be reached or the device is not connected."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "bridge_unavailable"


class DeviceNotConnectedError(AppError):
    """The target device is not in a CONNECTED state."""

    status_code = status.HTTP_409_CONFLICT
    code = "device_not_connected"


class QueueUnavailableError(AppError):
    """Work was persisted but could not be handed to the task queue, so nothing will process it."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "queue_unavailable"


def _envelope(request: Request, code: str, message: str, details: dict[str, Any]) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "request_id": getattr(request.state, "request_id", None),
            "details": details,
        }
    }


def register_exception_handlers(app: FastAPI) -> None:
    """Attach all handlers to ``app``."""

    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> ORJSONResponse:
        if exc.status_code >= 500:
            logger.error("app_error", code=exc.code, message=exc.message, details=exc.details)
        return ORJSONResponse(
            status_code=exc.status_code,
            content=_envelope(request, exc.code, exc.message, exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> ORJSONResponse:
        details = {"errors": exc.errors()}
        return ORJSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=_envelope(request, "validation_error", "Request validation failed", details),
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> ORJSONResponse:
        code_map = {401: "unauthenticated", 403: "permission_denied", 404: "not_found", 429: "rate_limited"}
        return ORJSONResponse(
            status_code=exc.status_code,
            content=_envelope(request, code_map.get(exc.status_code, "http_error"), str(exc.detail), {}),
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> ORJSONResponse:
        logger.exception("unhandled_exception", error=str(exc))
        return ORJSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_envelope(request, "internal_error", "An internal error occurred", {}),
        )
