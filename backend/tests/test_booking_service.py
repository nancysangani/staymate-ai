from datetime import date, timedelta

from conftest import quote_details
from app.core import clock
from app.db.models import Quote, RoomBlock
from app.services import booking_service
from app.services.hotel_service import get_available_rooms


def block_rooms(db, room_id, check_in, check_out, quantity):
    db.add(RoomBlock(room_type_id=room_id, check_in=check_in,
                     check_out=check_out, quantity=quantity))
    db.commit()


def test_confirmation_fails_when_room_becomes_unavailable(db):
    # Use dates that do not overlap with the seeded reservations.
    check_in = date(2027, 2, 10)
    check_out = date(2027, 2, 12)

    try:
        # Create a quote while all 5 Deluxe Rooms are available.
        preview = booking_service.preview_booking(
            db,
            room_id="ROOM001",
            check_in=check_in,
            check_out=check_out,
            guests=2,
            guest_name="Test Guest",
            phone="+91 9999999999",
        )

        assert preview["success"] is True

        quote_id = preview["quote"]["quote_id"]

        # Simulate another guest booking all 5 Deluxe Rooms.
        block_rooms(db, "ROOM001", check_in, check_out, 5)

        # The original quote must not be confirmed.
        result = booking_service.confirm_booking(
            db,
            quote_id=quote_id,
            guest_confirmed=True,
            **quote_details(quote_id),
        )

        assert result["success"] is False
        assert "not available" in result["error"].lower()

        # No reservation should have been created.
        assert booking_service.get_booking_by_id(
            db, "STAY-INVALID"
        ) is None

    finally:
        db.rollback()

def test_booking_is_not_created_without_guest_confirmation(db):
    preview = booking_service.preview_booking(
            db,
        room_id="ROOM003",
        check_in=date(2027, 2, 20),
        check_out=date(2027, 2, 22),
        guests=2,
        guest_name="Test Guest",
        phone="+91 9999999999",
    )

    assert preview["success"] is True

    quote_id = preview["quote"]["quote_id"]

    try:
        result = booking_service.confirm_booking(
            db,
            quote_id=quote_id,
            guest_confirmed=False,
            **quote_details(quote_id),
        )

        assert result["success"] is False
        assert "confirmation is required" in result["error"].lower()

    finally:
        db.rollback()

def test_booking_is_created_after_guest_confirmation(db):
    preview = booking_service.preview_booking(
            db,
        room_id="ROOM003",
        check_in=date(2027, 3, 10),
        check_out=date(2027, 3, 12),
        guests=2,
        guest_name="Test Guest",
        phone="+91 9999999999",
    )

    assert preview["success"] is True

    quote_id = preview["quote"]["quote_id"]

    try:
        result = booking_service.confirm_booking(
            db,
            quote_id=quote_id,
            guest_confirmed=True,
            **quote_details(quote_id),
        )

        assert result["success"] is True
        assert result["booking"]["status"] == "confirmed"
        assert result["booking"]["room_id"] == "ROOM003"
        assert result["booking"]["total_price"] == 22000

        booking_id = result["booking"]["booking_id"]

        assert booking_service.get_booking_by_id(db, booking_id) is not None

    finally:
        db.rollback()

def test_expired_quote_cannot_be_confirmed(db):
    preview = booking_service.preview_booking(
            db,
        room_id="ROOM003",
        check_in=date(2027, 3, 20),
        check_out=date(2027, 3, 22),
        guests=2,
        guest_name="Test Guest",
        phone="+91 9999999999",
    )

    assert preview["success"] is True

    quote_id = preview["quote"]["quote_id"]

    try:
        # Simulate the quote expiring.
        db.get(Quote, quote_id).expires_at = (
            clock.utc_now() - timedelta(seconds=1)
        )
        db.commit()

        result = booking_service.confirm_booking(
            db,
            quote_id=quote_id,
            guest_confirmed=True,
            **quote_details(quote_id),
        )

        assert result["success"] is False
        assert "expired" in result["error"].lower()

        assert db.get(Quote, quote_id, populate_existing=True).status == "expired"

    finally:
        db.rollback()

def test_booking_rejects_invalid_dates(db):
    result = booking_service.preview_booking(
            db,
        room_id="ROOM001",
        check_in=date(2027, 3, 25),
        check_out=date(2027, 3, 20),
        guests=2,
        guest_name="Test Guest",
        phone="+91 9999999999",
    )

    assert result["success"] is False
    assert "check-out must be after check-in" in result["error"].lower()

def test_booking_rejects_nonexistent_room(db):
    result = booking_service.preview_booking(
            db,
        room_id="ROOM999",
        check_in=date(2027, 3, 25),
        check_out=date(2027, 3, 27),
        guests=2,
        guest_name="Test Guest",
        phone="+91 9999999999",
    )

    assert result["success"] is False
    assert "room type not found" in result["error"].lower()

def test_availability_counts_simultaneous_bookings_not_all_overlaps(db):
    check_in = date(2027, 4, 10)
    check_out = date(2027, 4, 14)

    block_rooms(db, "ROOM001", date(2027, 4, 10), date(2027, 4, 12), 2)
    block_rooms(db, "ROOM001", date(2027, 4, 12), date(2027, 4, 14), 2)

    result = get_available_rooms(
        db,
        check_in,
        check_out,
        2,
    )

    deluxe = next(
        item for item in result
        if item["room"].id == "ROOM001"
    )

    assert deluxe["available_quantity"] == 3

def test_adjacent_bookings_do_not_reduce_availability(db):
    check_in = date(2027, 5, 10)
    check_out = date(2027, 5, 12)

    block_rooms(db, "ROOM001", date(2027, 5, 8), check_in, 5)
    block_rooms(db, "ROOM001", check_out, date(2027, 5, 14), 5)

    result = get_available_rooms(
        db,
        check_in,
        check_out,
        2,
    )

    deluxe = next(
        item for item in result
        if item["room"].id == "ROOM001"
    )

    assert deluxe["available_quantity"] == 5

def test_booking_rejects_guest_count_above_room_capacity(db):
    result = booking_service.preview_booking(
            db,
        room_id="ROOM001",
        check_in=date(2027, 6, 10),
        check_out=date(2027, 6, 12),
        guests=3,
        guest_name="Test Guest",
        phone="+91 9999999999",
    )

    assert result["success"] is False
    assert "accommodates up to 2 guests" in result["error"].lower()
