"""Discarding quotes and checking the agreed details on confirmation."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from conftest import confirmation
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db.models import Booking, Quote
from app.main import app
from app.services import booking_service

client = TestClient(app)
TOKEN = "test-staymate-token"
HEADERS = {"x-staymate-token": TOKEN}
STAY = {"room_id": "ROOM001", "check_in": "2027-03-01",
        "check_out": "2027-03-03", "guests": 2,
        "guest_name": "Private Person", "phone": "+91 98765 43210"}


@pytest.fixture(autouse=True)
def configure_test_token(monkeypatch):
    monkeypatch.setenv("STAYMATE_WEBHOOK_TOKEN", TOKEN)


def make_quote():
    response = client.post("/api/bookings/preview", headers=HEADERS, json=STAY)
    return response.json()["quote"]["quote_id"]


def confirm(body):
    return client.post("/api/bookings/confirm", headers=HEADERS, json=body)


def discard(quote_id):
    return client.post("/api/bookings/quotes/discard", headers=HEADERS,
                       json={"quote_id": quote_id})


def state(db, quote_id):
    db.rollback()
    return db.get(Quote, quote_id).status


def bookings(db):
    db.rollback()
    return db.scalar(select(func.count()).select_from(Booking))


def test_discarded_quote_cannot_be_confirmed(db):
    quote_id = make_quote()

    first, repeat = discard(quote_id), discard(quote_id)

    assert first.status_code == 200
    assert first.json() == {"success": True, "quote_status": "discarded"}
    assert repeat.json() == first.json()
    assert confirm(confirmation(quote_id)).status_code == 400
    assert state(db, quote_id) == "discarded"
    assert bookings(db) == 0


def test_discard_does_not_cancel_a_booking(db):
    quote_id = make_quote()
    body = confirmation(quote_id)
    booked = confirm(body)

    response = discard(quote_id)

    assert response.json() == {"success": True, "quote_status": "consumed"}
    assert confirm(body).json() == booked.json()
    assert bookings(db) == 1


@pytest.mark.parametrize("quote_id", ["", "QUOTE-UNKNOWN", "Q\x00"])
def test_discard_unknown_quote(quote_id):
    response = discard(quote_id)

    assert response.status_code == 404
    assert response.json()["detail"] == "Quote not found."


@pytest.mark.parametrize(
    "changes",
    [
        {"room_id": "ROOM002"},
        {"check_in": "2027-03-02"},
        {"check_out": "2027-03-04"},
        {"guests": 1},
    ],
)
@pytest.mark.parametrize("already_booked", [False, True])
def test_different_details_are_refused(db, changes, already_booked):
    quote_id = make_quote()
    body = confirmation(quote_id)
    if already_booked:
        confirm(body)

    response = confirm({**body, **changes})

    assert response.status_code == 400
    assert response.json()["detail"] == booking_service.DETAILS_MISMATCH
    assert "booking_id" not in response.text
    assert bookings(db) == int(already_booked)


@pytest.mark.parametrize("attempt", range(5))
def test_concurrent_discard_and_confirm_agree(db, attempt):
    quote_id = make_quote()
    body = confirmation(quote_id)
    barrier = Barrier(2)

    def run(action):
        barrier.wait()
        return action()

    with ThreadPoolExecutor(2) as pool:
        confirming = pool.submit(run, lambda: confirm(body))
        discarding = pool.submit(run, lambda: discard(quote_id))
        confirmed, discarded = confirming.result(), discarding.result()

    # Only two outcomes are allowed. A 500 or 503 from either call must fail.
    assert confirmed.status_code in (200, 400), confirmed.text
    assert discarded.status_code == 200, discarded.text

    if confirmed.status_code == 200:  # confirmation won
        assert discarded.json()["quote_status"] == "consumed"
        assert state(db, quote_id) == "consumed"
        assert bookings(db) == 1
    else:  # discard won
        assert confirmed.json()["detail"] == booking_service.UNAVAILABLE_QUOTE
        assert discarded.json()["quote_status"] == "discarded"
        assert state(db, quote_id) == "discarded"
        assert bookings(db) == 0
