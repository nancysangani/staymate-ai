from datetime import date, datetime, timedelta, timezone

import pytest
from conftest import confirmation, quote_details
from fastapi.testclient import TestClient

from app.core import clock
from app.db.models import Booking, Quote
from app.main import app
from app.services import booking_service
from app.services.booking_policy import validate_stay

client = TestClient(app)
TOKEN = "test-staymate-token"
HEADERS = {"x-staymate-token": TOKEN}
TODAY = date(2027, 1, 1)


@pytest.fixture(autouse=True)
def configure_test_token(monkeypatch):
    monkeypatch.setenv("STAYMATE_WEBHOOK_TOKEN", TOKEN)


def stay(start_offset, nights):
    check_in = TODAY + timedelta(days=start_offset)
    return check_in, check_in + timedelta(days=nights)


def guest_payload(check_in, check_out):
    return {
        "room_id": "ROOM003",
        "check_in": check_in.isoformat(),
        "check_out": check_out.isoformat(),
        "guests": 2,
        "guest_name": "Test Guest",
        "phone": "+91 98765 43210",
    }


@pytest.mark.parametrize(
    "start_offset,nights,expected",
    [
        (-1, 2, "past"),
        (0, 1, None),
        (5, 0, "after check-in"),
        (5, -1, "after check-in"),
        (5, 30, None),
        (5, 31, "longer than 30 nights"),
        (365, 1, None),
        (365, 30, None),
        (366, 1, "365 days in advance"),
    ],
)
def test_policy_boundaries(start_offset, nights, expected):
    error = validate_stay(*stay(start_offset, nights))

    if expected is None:
        assert error is None
    else:
        assert expected in error


@pytest.mark.parametrize(
    "start_offset,nights", [(-1, 1), (5, 0), (5, 31), (366, 1)]
)
def test_availability_and_preview_give_the_same_error(start_offset, nights):
    check_in, check_out = stay(start_offset, nights)
    payload = guest_payload(check_in, check_out)

    availability = client.post(
        "/api/hotel/rooms/availability", headers=HEADERS, json=payload
    )
    preview = client.post("/api/bookings/preview", headers=HEADERS, json=payload)

    assert availability.status_code == preview.status_code == 400
    assert availability.json()["detail"] == preview.json()["detail"]
    assert preview.json()["detail"] == validate_stay(check_in, check_out)


def test_extremely_long_range_is_rejected_before_searching(monkeypatch, db):
    from app.tools import hotel_tools

    def fail(*args):
        raise AssertionError("inventory must not be searched")

    monkeypatch.setattr(hotel_tools, "get_available_rooms", fail)

    result = hotel_tools.room_availability_tool(db, "2027-01-01", "9999-01-01", 1)

    assert result["success"] is False


@pytest.mark.parametrize(
    "moment,expected",
    [
        (datetime(2027, 1, 1, 18, 29, tzinfo=timezone.utc), date(2027, 1, 1)),
        (datetime(2027, 1, 1, 18, 30, tzinfo=timezone.utc), date(2027, 1, 2)),
    ],
)
def test_today_follows_hotel_time_zone(set_time, moment, expected):
    set_time(moment)

    assert clock.hotel_today() == expected


def test_confirmation_rechecks_dates(set_time, db):
    quote = client.post(
        "/api/bookings/preview", headers=HEADERS, json=guest_payload(*stay(0, 1))
    ).json()["quote"]

    # Midnight passes at the hotel while the quote is still valid.
    quote_id = quote["quote_id"]
    db.get(Quote, quote_id).expires_at = datetime(
        2027, 1, 1, 18, 35, tzinfo=timezone.utc
    )
    db.commit()
    set_time(datetime(2027, 1, 1, 18, 31, tzinfo=timezone.utc))

    response = client.post(
        "/api/bookings/confirm",
        headers=HEADERS,
        json=confirmation(quote_id),
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Check-in date cannot be in the past."
    assert db.query(Booking).count() == 0


def test_quote_expires_after_ten_minutes(set_time, db):
    quote_id = client.post(
        "/api/bookings/preview", headers=HEADERS, json=guest_payload(*stay(5, 1))
    ).json()["quote"]["quote_id"]

    set_time(datetime(2027, 1, 1, 6, 10, tzinfo=timezone.utc))
    result = booking_service.confirm_booking(
        db, quote_id, True, **quote_details(quote_id)
    )

    assert "expired" in result["error"]
