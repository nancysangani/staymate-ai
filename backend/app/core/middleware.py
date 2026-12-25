"""Request IDs, access logging and the last-resort error handler."""

import logging
import time
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import error_response
from app.core.logging import request_id_var

logger = logging.getLogger("staymate.requests")


class RequestContextMiddleware:
    """Catch unexpected errors here, not in an `Exception` handler.

    Starlette re-raises after an `Exception` handler runs, which makes the
    server print the full traceback, including the exception message.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = uuid4().hex
        token = request_id_var.set(request_id)
        started_at = time.perf_counter()
        status_code = 500
        response_started = False

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = message["status"]
                message["headers"] = [
                    *message.get("headers", []),
                    (b"x-request-id", request_id.encode()),
                ]
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception:
            logger.exception("Unhandled exception")
            if response_started:
                # Too late to send an error body; end the connection without
                # passing on the original (possibly sensitive) message.
                raise RuntimeError("Response failed after it started") from None
            response = error_response(500, "An internal error occurred.")
            await response(scope, receive, send_with_request_id)
        finally:
            # Log the route template, never the raw path: it can hold a
            # booking reference.
            route = scope.get("route")
            logger.info(
                "Request completed",
                extra={
                    "method": scope["method"],
                    "route": getattr(route, "path", "<unmatched>"),
                    "status_code": status_code,
                    "duration_ms": round((time.perf_counter() - started_at) * 1000, 2),
                },
            )
            request_id_var.reset(token)
