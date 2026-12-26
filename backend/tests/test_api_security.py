
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.db.models import Quote

TEST_TOKEN = "test-staymate-token"

client = TestClient(app)

AUTH_HEADERS = {
    "x-staymate-token": TEST_TOKEN
}

INVALID_HEADERS = {
    "x-staymate-token": "incorrect-token"
}


@pytest.fixture(autouse=True)
def configure_test_token(monkeypatch):
    monkeypatch.setenv("STAYMATE_WEBHOOK_TOKEN", TEST_TOKEN)


PROTECTED_ENDPOINTS = [
    ("GET", "/api/hotel/info"),
    ("GET", "/api/hotel/rooms"),
    ("POST", "/api/hotel/rooms/availability"),
    ("POST", "/api/bookings/preview"),
    ("POST", "/api/bookings/confirm"),
    ("POST", "/api/bookings/quotes/discard"),
    ("GET", "/api/bookings/STAY-INVALID"),
]


@pytest.mark.parametrize("method,path", PROTECTED_ENDPOINTS)
def test_protected_endpoints_reject_missing_token(method, path):
    response = client.request(method, path)

    assert response.status_code == 401


@pytest.mark.parametrize("method,path", PROTECTED_ENDPOINTS)
def test_protected_endpoints_reject_invalid_token(method, path):
    response = client.request(
        method,
        path,
        headers=INVALID_HEADERS,
    )

    assert response.status_code == 401


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/api/hotel/info"),
        ("GET", "/api/hotel/rooms"),
    ],
)
def test_hotel_endpoints_accept_valid_token(method, path):
    response = client.request(
        method,
        path,
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200


def test_booking_preview_accepts_valid_token(db):
    response = client.post(
        "/api/bookings/preview",
        headers=AUTH_HEADERS,
        json={
            "room_id": "ROOM003",
            "check_in": "2027-07-10",
            "check_out": "2027-07-12",
            "guests": 2,
            "guest_name": "Security Test",
            "phone": "+91 9999999999",
        },
    )

    assert response.status_code == 200

    data = response.json()
    assert data["success"] is True

    quote_id = data["quote"]["quote_id"]

    assert db.get(Quote, quote_id) is not None
