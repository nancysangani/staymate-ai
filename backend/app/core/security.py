import logging
import os
import secrets

from fastapi import Header, HTTPException, Request

from app.core.config import Settings, get_settings
from app.core.rate_limit import limiter

logger = logging.getLogger("staymate.security")

# `secrets.token_urlsafe(32)` gives 43 characters.
MIN_PRODUCTION_TOKEN_LENGTH = 32
TRUST_EVERY_PROXY = {"*", "0.0.0.0/0", "::/0"}


def check_startup_security(settings: Settings) -> None:
    """Refuse to start an unsafe production server. Never reports values."""
    if not settings.is_production:
        return

    token = os.getenv("STAYMATE_WEBHOOK_TOKEN", "").strip()

    if not token:
        raise RuntimeError("STAYMATE_WEBHOOK_TOKEN must be set in production.")

    # Invalid attempts are only slowed down, so the token must be unguessable.
    if len(token) < MIN_PRODUCTION_TOKEN_LENGTH:
        raise RuntimeError(
            "STAYMATE_WEBHOOK_TOKEN is too short for production: use at least "
            f"{MIN_PRODUCTION_TOKEN_LENGTH} random characters."
        )

    trusted = os.getenv("FORWARDED_ALLOW_IPS", "").split(",")

    if any(entry.strip() in TRUST_EVERY_PROXY for entry in trusted):
        raise RuntimeError(
            "FORWARDED_ALLOW_IPS must not trust every address: callers could "
            "choose the address they are counted under."
        )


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

    if not x_staymate_token or not secrets.compare_digest(
        # Bytes, because comparing non-ASCII strings raises TypeError.
        x_staymate_token.encode(), expected_token.encode()
    ):
        # Only failing requests are limited. Several callers can share one
        # proxy address, and one of them must not lock out the others.
        wait = limiter.hit(failures, settings.rate_limit_auth_failures)
        if wait:
            raise _too_many(wait)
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
