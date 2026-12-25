
import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

AUTH_HEADERS = {
    "x-staymate-token": "test-staymate-token"
}


@pytest.fixture(autouse=True)
def configure_test_token(monkeypatch):
    monkeypatch.setenv(
        "STAYMATE_WEBHOOK_TOKEN",
        "test-staymate-token",
    )


VALID_BOOKING = {
    "room_id": "ROOM003",
    "check_in": "2027-08-10",
    "check_out": "2027-08-12",
    "guests": 2,
    "guest_name": "Test Guest",
    "phone": "+91 9999999999",
}


# Booking request validation

@pytest.mark.parametrize(
    "overrides",
    [
        {"room_id": None},
        {"check_in": "invalid-date"},
        {"check_out": "invalid-date"},
        {"guests": 0},
        {"guests": -1},
        {"guests": 11},
        {"guest_name": "A"},
        {"phone": "invalid-phone"},
        {"email": "invalid-email"},
    ],
)
def test_booking_preview_rejects_invalid_fields(overrides):
    payload = {**VALID_BOOKING, **overrides}

    response = client.post(
        "/api/bookings/preview",
        headers=AUTH_HEADERS,
        json=payload,
    )

    assert response.status_code == 422


def test_booking_preview_rejects_missing_required_field():
    payload = VALID_BOOKING.copy()
    payload.pop("guest_name")

    response = client.post(
        "/api/bookings/preview",
        headers=AUTH_HEADERS,
        json=payload,
    )

    assert response.status_code == 422


def test_booking_preview_rejects_checkout_before_checkin():
    payload = {
        **VALID_BOOKING,
        "check_in": "2027-08-12",
        "check_out": "2027-08-10",
    }

    response = client.post(
        "/api/bookings/preview",
        headers=AUTH_HEADERS,
        json=payload,
    )

    assert response.status_code == 400


def test_booking_preview_accepts_optional_missing_email():
    response = client.post(
        "/api/bookings/preview",
        headers=AUTH_HEADERS,
        json=VALID_BOOKING,
    )

    assert response.status_code == 200
    assert response.json()["success"] is True


# Availability request validation

@pytest.mark.parametrize(
    "overrides",
    [
        {"check_in": "not-a-date"},
        {"check_out": "not-a-date"},
        {"guests": 0},
        {"guests": -2},
        {"guests": 11},
    ],
)
def test_availability_rejects_invalid_fields(overrides):
    payload = {
        "check_in": "2027-08-10",
        "check_out": "2027-08-12",
        "guests": 2,
    }

    payload.update(overrides)

    response = client.post(
        "/api/hotel/rooms/availability",
        headers=AUTH_HEADERS,
        json=payload,
    )

    assert response.status_code == 422


def test_availability_rejects_missing_required_field():
    response = client.post(
        "/api/hotel/rooms/availability",
        headers=AUTH_HEADERS,
        json={
            "check_in": "2027-08-10",
            "check_out": "2027-08-12",
        },
    )

    assert response.status_code == 422


def test_availability_rejects_checkout_before_checkin():
    response = client.post(
        "/api/hotel/rooms/availability",
        headers=AUTH_HEADERS,
        json={
            "check_in": "2027-08-12",
            "check_out": "2027-08-10",
            "guests": 2,
        },
    )

    assert response.status_code == 400
