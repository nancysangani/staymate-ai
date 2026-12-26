"""Discarding quotes and checking the agreed details on confirmation."""

import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from threading import Barrier, Event

import pytest
from conftest import FROZEN_NOW, confirmation
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db.models import Booking, Quote, RoomType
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
def paused_confirmation(monkeypatch, then=None):
    """Pause after confirm has its locks and before it has written anything.

    `then` replaces the availability check that follows, to make confirm fail.
    """
    gate = Gate()
    real_check = booking_service._room_problem

    def check(session, *args):
        gate.pause(session)
        return (then or real_check)(session, *args)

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


# Quotes that already failed to confirm


def expire(db, set_time, quote_id):
    set_time(FROZEN_NOW + timedelta(minutes=10))


def change_price(db, set_time, quote_id):
    db.execute(update(RoomType).where(RoomType.id == "ROOM001")
               .values(price_per_night=4600))
    db.commit()


@pytest.mark.parametrize(
    "cause,failed_status", [(expire, "expired"), (change_price, "price_changed")]
)
def test_discard_expired_or_price_changed_quote(
    db, set_time, cause, failed_status
):
    quote_id = make_quote()
    body = confirmation(quote_id)
    cause(db, set_time, quote_id)
    assert confirm(body).status_code == 400
    assert state(db, quote_id) == failed_status

    response = discard(quote_id)

    assert response.status_code == 200, response.text
    assert response.json() == {"success": True, "quote_status": "discarded"}
    assert state(db, quote_id) == "discarded"
    assert confirm(body).status_code == 400
    assert bookings(db) == 0


def test_discard_quote_past_expiry_that_was_never_confirmed(db, set_time):
    quote_id = make_quote()
    expire(db, set_time, quote_id)

    assert discard(quote_id).json()["quote_status"] == "discarded"
    assert state(db, quote_id) == "discarded"


# Lock timeouts and failed confirmations


def test_discard_lock_timeout_is_503_and_changes_nothing(db):
    """Waits for the real 5 second lock timeout."""
    quote_id = make_quote()
    db.get(Quote, quote_id, with_for_update=True)  # held by this test

    response = discard(quote_id)

    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "service_unavailable"
    assert "quote_status" not in response.text
    assert state(db, quote_id) == "pending"  # also releases the lock
    assert discard(quote_id).json()["quote_status"] == "discarded"


def refuse(session, *args):
    return "This room is not available for those dates."


def lose_connection(session, *args):
    raise OperationalError("confirm", {}, Exception("lost connection"))


@pytest.mark.parametrize(
    "failure,status", [(refuse, 400), (lose_connection, 503)]
)
def test_discard_waiting_on_a_failed_confirmation(
    monkeypatch, db, failure, status
):
    quote_id = make_quote()
    body = confirmation(quote_id)

    with ThreadPoolExecutor(2) as pool, paused_confirmation(
        monkeypatch, then=failure
    ) as gate:
        confirming = pool.submit(confirm, body)
        assert gate.reached.wait(5)

        discarding = pool.submit(discard, quote_id)
        assert_waits_for(gate, discarding)
        gate.release.set()

        confirmed = confirming.result(timeout=5)
        discarded = discarding.result(timeout=5)

    assert confirmed.status_code == status, confirmed.text
    assert discarded.status_code == 200, discarded.text
    assert discarded.json()["quote_status"] == "discarded"
    assert state(db, quote_id) == "discarded"
    assert bookings(db) == 0
