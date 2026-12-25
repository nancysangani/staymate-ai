"""The application's only source of the current time.

Tests replace `utc_now` to control the date.
"""

from datetime import date, datetime, timezone

from app.core.config import get_settings


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def hotel_today() -> date:
    """Today's date at the hotel, whatever the server's time zone is."""
    return utc_now().astimezone(get_settings().hotel_tz).date()
