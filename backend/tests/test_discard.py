"""Discarding quotes and checking the agreed details on confirmation."""

import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier, Event

import pytest
from conftest import confirmation
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select, text
from sqlalchemy.orm import Session

from app.db.models import Booking, Quote
from app.db.session import get_engine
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


# Controlled orderings. The first request is paused inside its transaction,
# and the second is released only after the first holds its lock.


class Gate:
    """Holds one request open inside its transaction."""

    def __init__(self):
        self.reached = Event()
        self.release = Event()
        self.pid = None  # PostgreSQL process of the paused transaction

    def pause(self, session):
        if self.reached.is_set():  # only the first request pauses
            return
        # Run on the connection, so that nothing pending is flushed.
        self.pid = session.connection().scalar(text("SELECT pg_backend_pid()"))
        self.reached.set()
        assert self.release.wait(10), "the test never released the request"


@contextmanager
def paused_confirmation(monkeypatch):
    """Pause after confirm has its locks and before it has written anything."""
    gate = Gate()
    real_check = booking_service._room_problem

    def check(session, *args):
        gate.pause(session)
        return real_check(session, *args)

    monkeypatch.setattr(booking_service, "_room_problem", check)
    try:
        yield gate
    finally:
        gate.release.set()


@contextmanager
def paused_discard():
    """Pause before discard writes its status change."""
    gate = Gate()
    event.listen(Session, "before_commit", gate.pause)
    try:
        yield gate
    finally:
        gate.release.set()
        event.remove(Session, "before_commit", gate.pause)


def assert_waits_for(gate, request):
    """Return once PostgreSQL reports `request` blocked by the paused one."""
    blocked = text(
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE :pid = ANY(pg_blocking_pids(pid))"
    )
    give_up = time.monotonic() + 4  # failure guard, below the lock timeout

    with get_engine().connect().execution_options(
        isolation_level="AUTOCOMMIT"
    ) as observer:
        while not observer.scalar(blocked, {"pid": gate.pid}):
            assert not request.done(), "second request did not wait for the lock"
            assert time.monotonic() < give_up, "no lock wait was observed"


def test_confirmation_locks_first_then_discard_waits(monkeypatch, db):
    quote_id = make_quote()
    body = confirmation(quote_id)

    with ThreadPoolExecutor(2) as pool, paused_confirmation(monkeypatch) as gate:
        confirming = pool.submit(confirm, body)
        assert gate.reached.wait(5)

        discarding = pool.submit(discard, quote_id)
        assert_waits_for(gate, discarding)
        gate.release.set()

        confirmed = confirming.result(timeout=5)
        discarded = discarding.result(timeout=5)

    assert confirmed.status_code == 200, confirmed.text
    assert discarded.status_code == 200, discarded.text
    assert discarded.json() == {"success": True, "quote_status": "consumed"}
    assert state(db, quote_id) == "consumed"
    assert bookings(db) == 1
    assert db.scalar(select(Booking.quote_id)) == quote_id
    assert confirm(body).json() == confirmed.json()


def test_discard_locks_first_then_confirmation_waits(db):
    quote_id = make_quote()
    body = confirmation(quote_id)

    with ThreadPoolExecutor(2) as pool, paused_discard() as gate:
        discarding = pool.submit(discard, quote_id)
        assert gate.reached.wait(5)

        confirming = pool.submit(confirm, body)
        assert_waits_for(gate, confirming)
        gate.release.set()

        discarded = discarding.result(timeout=5)
        confirmed = confirming.result(timeout=5)

    assert discarded.status_code == 200, discarded.text
    assert discarded.json() == {"success": True, "quote_status": "discarded"}
    assert confirmed.status_code == 400, confirmed.text
    assert confirmed.json()["detail"] == booking_service.UNAVAILABLE_QUOTE
    assert state(db, quote_id) == "discarded"
    assert bookings(db) == 0
    assert confirm(body).status_code == 400
    assert bookings(db) == 0
