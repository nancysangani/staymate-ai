"""Consistent error responses.

Every error body keeps FastAPI's original `detail` key, so existing clients
(including voice agent tools) keep working, and adds an `error` object.
"""

import logging
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import request_id_var

logger = logging.getLogger("staymate.errors")

ERROR_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    413: "payload_too_large",
    422: "validation_error",
    429: "rate_limited",
    500: "internal_error",
    503: "service_unavailable",
}


def error_response(
    status_code: int,
    detail: Any,
    message: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    if message is None:
        message = (
            detail if isinstance(detail, str) else HTTPStatus(status_code).phrase
        )

    return JSONResponse(
        status_code=status_code,
        content={
            "detail": detail,
            "error": {
                "code": ERROR_CODES.get(status_code, "http_error"),
                "message": message,
                "request_id": request_id_var.get(),
            },
        },
        headers=headers,
    )


async def handle_http_exception(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    return error_response(exc.status_code, exc.detail, headers=exc.headers)


async def handle_validation_error(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    # Drop `input`, `ctx` and `url`: they echo submitted data and internals.
    detail = [
        {"type": item["type"], "loc": list(item["loc"]), "msg": item["msg"]}
        for item in exc.errors()
    ]
    return error_response(422, detail, message="Request validation failed.")


async def handle_database_unavailable(
    request: Request, exc: Exception
) -> JSONResponse:
    """Connection failures, lock timeouts and pool exhaustion."""
    logger.error("Database unavailable", exc_info=exc)
    return error_response(
        503, "The service is temporarily unavailable. Please try again."
    )


async def handle_database_error(request: Request, exc: DBAPIError) -> JSONResponse:
    if isinstance(exc, (OperationalError, InterfaceError)) or (
        exc.connection_invalidated
    ):
        return await handle_database_unavailable(request, exc)

    logger.error("Database error", exc_info=exc)
    return error_response(500, "An internal error occurred.")


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, handle_http_exception)
    app.add_exception_handler(RequestValidationError, handle_validation_error)
    app.add_exception_handler(DBAPIError, handle_database_error)
    app.add_exception_handler(PoolTimeoutError, handle_database_unavailable)
