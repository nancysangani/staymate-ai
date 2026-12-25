import logging
import os
import secrets

from fastapi import Header, HTTPException, Request

from app.core.config import get_settings
from app.core.rate_limit import limiter

logger = logging.getLogger("staymate.security")


def _too_many(wait: int) -> HTTPException:
    logger.warning("Rate limit reached")
    return HTTPException(
        status_code=429,
        detail="Too many requests. Please try again shortly.",
        headers={"Retry-After": str(wait)},
    )


async def verify_webhook_token(
    request: Request,
    x_staymate_token: str | None = Header(default=None),
):
    expected_token = os.getenv("STAYMATE_WEBHOOK_TOKEN")

    if not expected_token:
        raise HTTPException(
            status_code=503,
            detail="Webhook authentication is not configured.",
        )

    settings = get_settings()
    # Behind a local proxy such as ngrok, Uvicorn sets this from the proxy's
    # X-Forwarded-For header. The application never reads that header itself.
    address = request.client.host if request.client else "unknown"
    failures = f"failures:{address}"

    # Checked before the token, so a blocked address cannot keep guessing.
    wait = limiter.wait(failures, settings.rate_limit_auth_failures)
    if wait:
        raise _too_many(wait)

    if not x_staymate_token or not secrets.compare_digest(
        # Bytes, because comparing non-ASCII strings raises TypeError.
        x_staymate_token.encode(), expected_token.encode()
    ):
        limiter.hit(failures, settings.rate_limit_auth_failures)
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API token.",
        )

    # There is one token, so this limit covers all authenticated traffic.
    wait = limiter.hit("requests", settings.rate_limit_requests)
    if wait:
        raise _too_many(wait)


async def limit_confirmations():
    """Extra limit for confirmation. Use after `verify_webhook_token`."""
    wait = limiter.hit("confirmations", get_settings().rate_limit_confirmations)
    if wait:
        raise _too_many(wait)
