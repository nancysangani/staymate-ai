from datetime import date

from sqlalchemy.orm import Session

from app.models.booking import BookingSummary
from app.services.booking_service import (
    preview_booking,
    confirm_booking,
    discard_quote,
    get_booking_by_id,
)


def preview_booking_tool(
    session: Session,
    room_id: str,
    check_in: str,
    check_out: str,
    guests: int,
    guest_name: str,
    phone: str,
    email: str | None = None,
):
    try:
        start_date = date.fromisoformat(check_in)
        end_date = date.fromisoformat(check_out)
    except ValueError:
        return {"success": False, "error": "Dates must use the YYYY-MM-DD format."}

    return preview_booking(
        session,
        room_id=room_id,
        check_in=start_date,
        check_out=end_date,
        guests=guests,
        guest_name=guest_name,
        phone=phone,
        email=email,
    )


def confirm_booking_tool(
    session: Session,
    quote_id: str,
    guest_confirmed: bool,
    room_id: str,
    check_in: date,
    check_out: date,
    guests: int,
):
    return confirm_booking(
        session,
        quote_id=quote_id,
        guest_confirmed=guest_confirmed,
        room_id=room_id,
        check_in=check_in,
        check_out=check_out,
        guests=guests,
    )


def discard_quote_tool(session: Session, quote_id: str):
    return discard_quote(session, quote_id)


def booking_lookup_tool(session: Session, booking_id: str):
    booking = get_booking_by_id(session, booking_id)

    if booking is None:
        return {"success": False, "error": "Booking not found."}

    # Return only non-personal fields: a booking reference alone should not
    # reveal who the guest is or how to contact them.
    summary = BookingSummary.model_validate(booking)
    return {"success": True, "booking": summary.model_dump()}
