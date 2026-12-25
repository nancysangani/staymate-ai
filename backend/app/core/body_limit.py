"""Reject large request bodies before the application parses them."""

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import error_response


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > self.max_bytes:
            await self._reject(scope, receive, send)
            return

        # Bodies here are small, so read it all while counting. This also
        # covers requests that send no Content-Length.
        body = bytearray()
        more_body = True

        while more_body:
            message = await receive()
            if message["type"] != "http.request":  # the client went away
                return

            body += message.get("body", b"")
            more_body = message.get("more_body", False)

            if len(body) > self.max_bytes:
                await self._reject(scope, receive, send)
                return

        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if replayed:
                return await receive()
            replayed = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay, send)

    async def _reject(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = error_response(413, "Request body is too large.")
        await response(scope, receive, send)
