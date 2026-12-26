"""The API behaviour that the voice agent's tools and prompt depend on.

If one of these fails, update docs/elevenlabs_tools.md and the prompt too.
"""

from datetime import timedelta

import pytest
from conftest import FROZEN_NOW, confirmation
from fastapi.testclient import TestClient

from app.db.models import Quote
from app.main import app

client = TestClient(app)
TOKEN = "test-staymate-token"
HEADERS = {"x-staymate-token": TOKEN}
GUEST = {"guest_name": "Private Person", "phone": "+91 98765 43210",
         "email": "private@example.com"}
STAY = {"room_id": "ROOM001", "check_in": "2027-03-01",
        "check_out": "2027-03-03", "guests": 2}

STAY_FIELDS = {"room_id", "room_name", "check_in", "check_out", "guests",
               "nights", "price_per_night", "total_price"}

TOOLS = {
    "get_hotel_information": ("get", "/api/hotel/info"),
    "get_room_information": ("get", "/api/hotel/rooms"),
    "check_room_availability": ("post", "/api/hotel/rooms/availability"),
    "preview_booking": ("post", "/api/bookings/preview"),
    "confirm_booking": ("post", "/api/bookings/confirm"),
    "lookup_booking": ("get", "/api/bookings/{booking_id}"),
    "discard_quote": ("post", "/api/bookings/quotes/discard"),
}

# Model name -> (required fields, optional fields)
BODIES = {
    "check_room_availability": (
        "AvailabilityRequest", {"check_in", "check_out", "guests"}, set()),
    "preview_booking": (
        "BookingRequest", {*STAY, "guest_name", "phone"}, {"email"}),
    "confirm_booking": (
        "BookingConfirmationRequest",
        {"quote_id", "guest_confirmed", "room_id", "check_in", "check_out",
         "guests"}, set()),
    "discard_quote": ("DiscardQuoteRequest", {"quote_id"}, set()),
}


@pytest.fixture(autouse=True)
def configure_test_token(monkeypatch):
    monkeypatch.setenv("STAYMATE_WEBHOOK_TOKEN", TOKEN)


def preview(**changes):
    return client.post("/api/bookings/preview", headers=HEADERS,
                       json={**STAY, **GUEST, **changes})


def confirm(quote_id, confirmed=True):
    return client.post("/api/bookings/confirm", headers=HEADERS,
                       json=confirmation(quote_id, confirmed))


def assert_no_guest_details(response):
    for value in GUEST.values():
        assert value not in response.text


@pytest.mark.parametrize("name", TOOLS)
def test_tool_endpoint_exists(name):
    method, path = TOOLS[name]

    assert method in app.openapi()["paths"][path]


@pytest.mark.parametrize("name", BODIES)
def test_tool_body_parameters(name):
    model, required, optional = BODIES[name]
    schema = app.openapi()["components"]["schemas"][model]

    assert set(schema["required"]) == required
    assert set(schema["properties"]) == required | optional


def test_preview_returns_only_what_the_agent_needs():
    response = preview()
    body = response.json()

    assert set(body) == {"success", "quote", "expires_in_seconds"}
    assert set(body["quote"]) == STAY_FIELDS | {"quote_id"}
    assert_no_guest_details(response)


def test_confirmation_and_its_retry_return_no_guest_details():
    quote_id = preview().json()["quote"]["quote_id"]

    first, retry = confirm(quote_id), confirm(quote_id)

    assert set(first.json()) == STAY_FIELDS | {"booking_id", "status"}
    assert first.json()["status"] == "confirmed"
    assert retry.json() == first.json()
    assert_no_guest_details(first)


def assert_definitive_refusal(response):
    """The prompt treats only this error code as "not booked"."""
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "bad_request"


def test_definitive_confirmation_failures_use_bad_request(set_time, db):
    expired = preview().json()["quote"]["quote_id"]
    declined = preview().json()["quote"]["quote_id"]

    assert_definitive_refusal(confirm(declined, confirmed=False))
    assert_definitive_refusal(confirm("QUOTE-UNKNOWN"))

    set_time(FROZEN_NOW + timedelta(minutes=10))
    assert_definitive_refusal(confirm(expired))
    assert db.get(Quote, expired).status == "expired"


@pytest.mark.parametrize("email", ["", "not provided"])
def test_a_placeholder_email_is_rejected_so_it_must_be_omitted(email):
    assert preview(email=email).status_code == 422
    assert preview(email=None).status_code == 200


def test_unknown_reference_uses_not_found():
    response = client.get("/api/bookings/STAY-00000000", headers=HEADERS)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize("value", ["yes", "true", "false", 1, 0, None])
def test_consent_must_be_a_real_boolean(db, value):
    quote_id = preview().json()["quote"]["quote_id"]

    response = confirm(quote_id, confirmed=value)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "guest_confirmed"]
    assert db.get(Quote, quote_id).status == "pending"
    assert confirm(quote_id).status_code == 200
