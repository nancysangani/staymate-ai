"""Date rules shared by availability, preview and confirmation."""

from datetime import date, timedelta

from app.core.clock import hotel_today
from app.core.config import get_settings


def validate_stay(check_in: date, check_out: date) -> str | None:
    """Return a guest-facing error message, or None if the dates are allowed."""
    settings = get_settings()
    today = hotel_today()

    if check_in < today:
        return "Check-in date cannot be in the past."

    if check_out <= check_in:
        return "Check-out must be after check-in."

    if (check_out - check_in).days > settings.max_stay_nights:
        return f"A stay cannot be longer than {settings.max_stay_nights} nights."

    if check_in > today + timedelta(days=settings.max_advance_days):
        return (
            "Check-in cannot be more than "
            f"{settings.max_advance_days} days in advance."
        )

    return None
