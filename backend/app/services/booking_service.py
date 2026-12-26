"""Quote and booking lifecycle.

Quote states: pending -> consumed | expired | price_changed | discarded.
A consumed quote stays consumed, and none of these can be booked again. A
quote never holds a room.

Confirmation is idempotent: repeating it for a consumed quote returns the
booking already made, so a lost response can safely be retried.
"""

from datetime import date, timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from app.db.models import (
    BOOKING_CONFIRMED,
    QUOTE_CONSUMED,
    QUOTE_DISCARDED,
    QUOTE_EXPIRED,
    QUOTE_PENDING,
    QUOTE_PRICE_CHANGED,
    Booking,
    Quote,
    RoomType,
)
from app.db.session import transaction
from app.services.booking_policy import validate_stay
from app.services.hotel_service import get_available_rooms

QUOTE_LIFETIME = timedelta(minutes=10)
# How long a retry can fetch the booking again.
REPLAY_WINDOW = timedelta(hours=24)
ID_ATTEMPTS = 5
# Booking references are read aloud, so they stay short.
BOOKING_ID_LENGTH = 8
QUOTE_ID_LENGTH = 16
UNAVAILABLE_QUOTE = "Quote not found or already used. Please create a new quote."
DETAILS_MISMATCH = (
    "The booking details do not match this quote. Please create a new quote."
)
QUOTE_NOT_FOUND = "Quote not found."


def _failure(message: str) -> dict:
    return {"success": False, "error": message}


def _is_storable(identifier: str) -> bool:
    # PostgreSQL text cannot contain NUL characters.
    return "\x00" not in identifier


def _insert_with_new_id(
    session: Session, model: type, prefix: str, length: int, **values
):
    """Insert a row, choosing another ID if the random one is taken."""
    for attempt in range(1, ID_ATTEMPTS + 1):
        record = model(id=f"{prefix}-{uuid4().hex[:length].upper()}", **values)

        try:
            # A savepoint: a collision keeps the outer transaction and locks.
            with session.begin_nested():
                session.add(record)
            return record
        except IntegrityError as error:
            constraint = error.orig.diag.constraint_name
            if constraint != f"pk_{model.__tablename__}" or attempt == ID_ATTEMPTS:
                raise


def _room_problem(
    session: Session,
    room: RoomType | None,
    check_in: date,
    check_out: date,
    guests: int,
) -> str | None:
    """Rules shared by preview and confirmation."""
    if room is None:
        return "Room type not found."

    if room.capacity < guests:
        return f"This room accommodates up to {room.capacity} guests."

    available = get_available_rooms(session, check_in, check_out, guests)

    if not any(item["room"].id == room.id for item in available):
        return "This room is not available for those dates."

    return None


def _stay_details(record: Quote | Booking, room_name: str) -> dict:
    nights = (record.check_out - record.check_in).days
    price = float(record.price_per_night)

    # No guest name, phone or email: callers already have them, and whatever
    # is returned here reaches the voice agent and its transcripts.
    return {
        "room_id": record.room_type_id,
        "room_name": room_name,
        "check_in": record.check_in,
        "check_out": record.check_out,
        "guests": record.guests,
        "nights": nights,
        "price_per_night": price,
        "total_price": price * nights,
    }


def _booking_dict(booking: Booking, room_name: str) -> dict:
    return {
        "booking_id": booking.id,
        "status": booking.status,
        **_stay_details(booking, room_name),
    }


def _replay_booking(session: Session, quote: Quote) -> dict:
    """Return the booking that an earlier confirmation of this quote made."""
    booking = session.scalar(select(Booking).where(Booking.quote_id == quote.id))

    if booking is None or utc_now() >= booking.created_at + REPLAY_WINDOW:
        return _failure(UNAVAILABLE_QUOTE)

    return {
        "success": True,
        "booking": _booking_dict(booking, booking.room_type.name),
    }


def preview_booking(
    session: Session,
    room_id: str,
    check_in: date,
    check_out: date,
    guests: int,
    guest_name: str,
    phone: str,
    email: str | None = None,
):
    date_error = validate_stay(check_in, check_out)
    if date_error:
        return _failure(date_error)

    if not 1 <= guests <= 10:
        return _failure("Guest count must be between 1 and 10.")

    with transaction(session):
        room = session.get(RoomType, room_id) if _is_storable(room_id) else None

        problem = _room_problem(session, room, check_in, check_out, guests)
        if problem:
            return _failure(problem)

        now = utc_now()
        quote = _insert_with_new_id(
            session,
            Quote,
            "QUOTE",
            QUOTE_ID_LENGTH,
            status=QUOTE_PENDING,
            room_type_id=room.id,
            check_in=check_in,
            check_out=check_out,
            guests=guests,
            guest_name=guest_name,
            phone=phone,
            email=email,
            price_per_night=room.price_per_night,
            created_at=now,
            expires_at=now + QUOTE_LIFETIME,
        )
        details = {"quote_id": quote.id, **_stay_details(quote, room.name)}

    return {
        "success": True,
        "quote": details,
        "expires_in_seconds": int(QUOTE_LIFETIME.total_seconds()),
    }


def discard_quote(session: Session, quote_id: str):
    """Make an unbooked quote unusable. Safe to repeat. Never cancels."""
    if not _is_storable(quote_id):
        return _failure(QUOTE_NOT_FOUND)

    with transaction(session):
        # The same row lock as confirmation, so one of the two goes first.
        quote = session.get(
            Quote, quote_id, with_for_update=True, populate_existing=True
        )

        if quote is None:
            return _failure(QUOTE_NOT_FOUND)

        if quote.status != QUOTE_CONSUMED:
            quote.status = QUOTE_DISCARDED

        status = quote.status

    return {"success": True, "quote_status": status}


def confirm_booking(
    session: Session,
    quote_id: str,
    guest_confirmed: bool,
    room_id: str,
    check_in: date,
    check_out: date,
    guests: int,
):
    if not guest_confirmed:
        return _failure(
            "Guest confirmation is required before creating a reservation."
        )

    if not _is_storable(quote_id):
        return _failure(UNAVAILABLE_QUOTE)

    with transaction(session):
        # Lock order is always quote, then room type, which avoids deadlocks.
        # The quote lock stops the same quote being booked twice. A second
        # caller waits here, then sees `consumed` and gets the same booking.
        quote = session.get(
            Quote, quote_id, with_for_update=True, populate_existing=True
        )

        if quote is None:
            return _failure(UNAVAILABLE_QUOTE)

        # Before the replay, so that an old booking is never reported as the
        # one the guest has just agreed to.
        agreed = (room_id, check_in, check_out, guests)
        quoted = (quote.room_type_id, quote.check_in, quote.check_out, quote.guests)
        if agreed != quoted:
            return _failure(DETAILS_MISMATCH)

        if quote.status == QUOTE_CONSUMED:
            return _replay_booking(session, quote)

        if quote.status != QUOTE_PENDING:
            return _failure(UNAVAILABLE_QUOTE)

        if utc_now() >= quote.expires_at:
            quote.status = QUOTE_EXPIRED
            return _failure(
                "This quote has expired. Please check availability again."
            )

        date_error = validate_stay(quote.check_in, quote.check_out)
        if date_error:
            return _failure(date_error)

        # The room type lock makes "check availability, then insert" safe:
        # other confirmations for this room type wait until this one commits.
        # NO KEY UPDATE still excludes other confirmations and price updates,
        # but lets new quotes reference the room type.
        room = session.get(
            RoomType,
            quote.room_type_id,
            with_for_update={"key_share": True},
            populate_existing=True,
        )

        if room.price_per_night != quote.price_per_night:
            quote.status = QUOTE_PRICE_CHANGED
            return _failure(
                "The room price has changed since this quote. "
                "Please create a new quote."
            )

        problem = _room_problem(
            session, room, quote.check_in, quote.check_out, quote.guests
        )
        if problem:
            return _failure(problem)

        booking = _insert_with_new_id(
            session,
            Booking,
            "STAY",
            BOOKING_ID_LENGTH,
            quote_id=quote.id,
            status=BOOKING_CONFIRMED,
            room_type_id=room.id,
            check_in=quote.check_in,
            check_out=quote.check_out,
            guests=quote.guests,
            guest_name=quote.guest_name,
            phone=quote.phone,
            email=quote.email,
            price_per_night=quote.price_per_night,
            created_at=utc_now(),
        )
        quote.status = QUOTE_CONSUMED
        session.flush()

        result = _booking_dict(booking, room.name)

    return {"success": True, "booking": result}


def get_booking_by_id(session: Session, booking_id: str):
    if not _is_storable(booking_id):
        return None

    # References are spoken or typed, so letter case must not matter.
    booking = session.get(Booking, booking_id.upper())

    if booking is None:
        return None

    return _booking_dict(booking, booking.room_type.name)
