"""Persistence, transactions, concurrency and migrations on real PostgreSQL."""

import os
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from datetime import date, timedelta
from threading import Barrier

import httpx
import pytest
from alembic import command
from conftest import BACKEND, FROZEN_NOW, alembic_config, confirmation, quote_details
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db import session as db_session
from app.db.models import Booking, Quote, RoomBlock, RoomType
from app.main import app
from app.services import booking_service

TOKEN = "test-staymate-token"
HEADERS = {"x-staymate-token": TOKEN}
CHECK_IN = date(2027, 3, 1)
CHECK_OUT = date(2027, 3, 3)
GUEST = {"guest_name": "Test Guest", "phone": "+91 98765 43210"}


@pytest.fixture(autouse=True)
def configure_test_token(monkeypatch):
    monkeypatch.setenv("STAYMATE_WEBHOOK_TOKEN", TOKEN)


def new_session():
    return Session(db_session.get_engine())


def make_quote(check_in=CHECK_IN, check_out=CHECK_OUT, room_id="ROOM001"):
    with new_session() as session:
        result = booking_service.preview_booking(
            session, room_id, check_in, check_out, 2, **GUEST
        )
    return result["quote"]["quote_id"]


def confirm(quote_id):
    with new_session() as session:
        return booking_service.confirm_booking(
            session, quote_id, True, **quote_details(quote_id)
        )


def block(db, quantity, room_id="ROOM001"):
    db.add(RoomBlock(room_type_id=room_id, check_in=CHECK_IN,
                     check_out=CHECK_OUT, quantity=quantity))


def count(db, model):
    db.rollback()  # start a new snapshot
    return db.scalar(select(func.count()).select_from(model))


def status_of(db, quote_id):
    db.rollback()
    return db.get(Quote, quote_id).status


# Quote lifecycle and pricing

def test_quote_does_not_reserve_a_room(db):
    block(db, 4)
    db.commit()

    first, second = make_quote(), make_quote()

    assert confirm(first)["success"] is True
    assert "not available" in confirm(second)["error"]
    assert status_of(db, second) == "pending"


def test_consumed_quote_cannot_create_a_second_booking(db):
    quote_id = make_quote()

    first = confirm(quote_id)
    second = confirm(quote_id)

    assert first["success"] is True
    assert second == first
    assert count(db, Booking) == 1
    assert status_of(db, quote_id) == "consumed"


def test_price_change_is_detected(db):
    quote_id = make_quote()
    db.execute(update(RoomType).where(RoomType.id == "ROOM001")
               .values(price_per_night=4600))
    db.commit()

    result = confirm(quote_id)

    assert "price has changed" in result["error"]
    assert status_of(db, quote_id) == "price_changed"
    assert count(db, Booking) == 0


def test_booking_keeps_quoted_price_after_later_change(db):
    booking = confirm(make_quote())["booking"]
    db.execute(update(RoomType).values(price_per_night=9999))
    db.commit()

    stored = booking_service.get_booking_by_id(db, booking["booking_id"])

    assert stored["price_per_night"] == 4500
    assert stored["total_price"] == 9000


def test_expiry_is_stored_in_the_database(set_time, db):
    quote_id = make_quote()
    expires_at = db.get(Quote, quote_id).expires_at

    assert expires_at == FROZEN_NOW + timedelta(minutes=10)

    set_time(expires_at)

    assert "expired" in confirm(quote_id)["error"]
    assert status_of(db, quote_id) == "expired"


# Retried confirmations

def confirm_over_http(quote_id, confirmed=True):
    return TestClient(app).post(
        "/api/bookings/confirm",
        headers=HEADERS,
        json=confirmation(quote_id, confirmed),
    )


def test_retry_returns_the_same_response(db):
    quote_id = make_quote()

    first = confirm_over_http(quote_id)
    retry = confirm_over_http(quote_id)

    assert first.status_code == retry.status_code == 200
    assert retry.json() == first.json()
    assert count(db, Booking) == 1


def test_retry_still_requires_guest_confirmation():
    quote_id = make_quote()
    confirm(quote_id)

    response = confirm_over_http(quote_id, confirmed=False)

    assert response.status_code == 400
    assert "booking_id" not in response.text


def test_retry_after_response_lost_during_commit(monkeypatch, db):
    quote_id = make_quote()

    details = quote_details(quote_id)

    with new_session() as session:
        real_commit = session.commit

        def commit_then_disconnect():
            real_commit()
            raise OperationalError("commit", {}, Exception("lost connection"))

        monkeypatch.setattr(session, "commit", commit_then_disconnect)

        with pytest.raises(OperationalError):
            booking_service.confirm_booking(
                session, quote_id, True, **details
            )

    assert confirm(quote_id)["success"] is True
    assert count(db, Booking) == 1


def test_retry_ignores_later_changes(set_time, db):
    quote_id = make_quote()
    first = confirm(quote_id)

    # Quote lifetime over, price changed, inventory full and dates passed.
    block(db, 4)
    db.execute(update(RoomType).values(price_per_night=9999))
    db.commit()
    set_time(FROZEN_NOW + timedelta(hours=23, minutes=59))

    assert confirm(quote_id) == first


def test_retry_is_refused_after_24_hours(set_time, db):
    quote_id = make_quote()
    confirm(quote_id)

    set_time(FROZEN_NOW + timedelta(hours=24))

    assert confirm(quote_id)["error"] == booking_service.UNAVAILABLE_QUOTE
    assert count(db, Booking) == 1


def test_retry_does_not_wait_for_the_room_lock(db):
    quote_id = make_quote()
    first = confirm(quote_id)
    db.get(RoomType, "ROOM001", with_for_update=True)

    with ThreadPoolExecutor(1) as pool:
        assert pool.submit(confirm, quote_id).result(timeout=3) == first


# Inventory

def test_exactly_five_rooms_can_be_booked():
    quotes = [make_quote() for _ in range(6)]

    results = [confirm(quote_id)["success"] for quote_id in quotes]

    assert results == [True] * 5 + [False]


def test_adjacent_stays_do_not_compete(db):
    block(db, 5)
    db.commit()

    before = make_quote(CHECK_IN - timedelta(days=2), CHECK_IN)
    after = make_quote(CHECK_OUT, CHECK_OUT + timedelta(days=2))

    assert confirm(before)["success"] and confirm(after)["success"]


@pytest.mark.parametrize(
    "changes",
    [{"check_out": CHECK_IN}, {"quantity": 0}, {"room_type_id": "NOPE"}],
)
def test_database_constraints_reject_bad_rows(db, changes):
    values = dict(room_type_id="ROOM001", check_in=CHECK_IN,
                  check_out=CHECK_OUT, quantity=1)
    db.add(RoomBlock(**{**values, **changes}))

    with pytest.raises(IntegrityError):
        db.commit()


# Transactions

def test_failed_commit_rolls_back_everything(monkeypatch, db):
    quote_id = make_quote()

    details = quote_details(quote_id)

    with new_session() as session:
        def fail():
            raise OperationalError("commit", {}, Exception("lost connection"))

        monkeypatch.setattr(session, "commit", fail)

        with pytest.raises(OperationalError):
            booking_service.confirm_booking(
                session, quote_id, True, **details
            )

    assert count(db, Booking) == 0
    assert status_of(db, quote_id) == "pending"
    assert confirm(quote_id)["success"] is True


# Concurrency

def run_together(function, arguments):
    barrier = Barrier(len(arguments))

    def run(argument):
        barrier.wait()
        return function(argument)

    with ThreadPoolExecutor(len(arguments)) as pool:
        return list(pool.map(run, arguments))


@pytest.mark.parametrize("attempt", range(3))
def test_concurrent_confirmations_do_not_oversell(db, attempt):
    block(db, 3)
    db.commit()
    quotes = [make_quote() for _ in range(10)]

    results = run_together(confirm, quotes)

    assert sum(result["success"] for result in results) == 2
    assert count(db, Booking) == 2


def test_concurrent_confirmation_of_one_quote_books_once(db):
    quote_id = make_quote()

    results = run_together(confirm, [quote_id] * 8)

    assert all(result["success"] for result in results)
    assert len({result["booking"]["booking_id"] for result in results}) == 1
    assert count(db, Booking) == 1


def test_confirmation_waits_for_lock_then_rechecks(db):
    quote_id = make_quote()

    # Hold the room type lock and take every room before releasing it.
    db.get(RoomType, "ROOM001", with_for_update=True)
    block(db, 5)
    db.flush()

    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(confirm, quote_id)
        with pytest.raises(TimeoutError):
            future.result(timeout=0.5)
        db.commit()
        result = future.result(timeout=5)

    assert "not available" in result["error"]
    assert count(db, Booking) == 0


# Failures

def test_database_outage_returns_503_without_details(monkeypatch):
    broken = Settings(
        database_url="postgresql+psycopg2://u:hidden-pw@127.0.0.1:1/x_test"
    )
    monkeypatch.setattr(db_session, "get_settings", lambda: broken)
    db_session.get_engine.cache_clear()

    try:
        response = TestClient(app).get("/api/hotel/rooms", headers=HEADERS)

        assert response.status_code == 503
        assert response.json()["error"]["code"] == "service_unavailable"
        assert "hidden-pw" not in response.text

        with pytest.raises(RuntimeError) as failure:
            db_session.verify_database()
        assert "hidden-pw" not in str(failure.value)
    finally:
        db_session.get_engine.cache_clear()


def test_database_url_is_hidden_in_settings_output():
    settings = Settings(database_url="postgresql://u:hidden-pw@localhost/x")

    assert "hidden-pw" not in repr(settings)


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("GET", "/api/bookings/STAY%00", None),
        ("POST", "/api/bookings/confirm",
         {"quote_id": "Q\x00", "guest_confirmed": True, "room_id": "ROOM001",
          "check_in": "2027-03-01", "check_out": "2027-03-03", "guests": 2}),
        ("POST", "/api/bookings/preview",
         {**GUEST, "room_id": "R\x00", "guests": 1,
          "check_in": "2027-03-01", "check_out": "2027-03-02"}),
        ("POST", "/api/bookings/preview",
         {**GUEST, "room_id": "ROOM001", "guests": 1, "email": "a\x00@b.co",
          "check_in": "2027-03-01", "check_out": "2027-03-02"}),
    ],
)
def test_nul_characters_are_client_errors(method, path, body):
    response = TestClient(app).request(method, path, headers=HEADERS, json=body)

    assert 400 <= response.status_code < 500


# Persistence across a real restart

class Server:
    """The application in its own process."""

    def __enter__(self):
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]

        self.url = f"http://127.0.0.1:{port}"
        self.process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--port",
             str(port), "--log-level", "warning", "--no-access-log"],
            cwd=BACKEND,
            env={**os.environ, "STAYMATE_WEBHOOK_TOKEN": TOKEN},
            stdout=subprocess.DEVNULL,
        )

        for _ in range(100):
            try:
                httpx.get(f"{self.url}/health", timeout=1)
                return self
            except httpx.TransportError:
                time.sleep(0.1)

        self.process.kill()
        raise AssertionError("The server did not start.")

    def __exit__(self, *args):
        self.process.terminate()
        self.process.wait(timeout=10)


def test_quotes_and_bookings_survive_a_restart():
    # The server uses the real clock, so these dates are relative to today.
    start = date.today() + timedelta(days=30)
    payload = {**GUEST, "room_id": "ROOM003", "guests": 2,
               "check_in": start.isoformat(),
               "check_out": (start + timedelta(days=2)).isoformat()}

    with Server() as server:
        quote = httpx.post(f"{server.url}/api/bookings/preview",
                           headers=HEADERS, json=payload).json()["quote"]

    with Server() as server:
        booking = httpx.post(
            f"{server.url}/api/bookings/confirm", headers=HEADERS,
            json=confirmation(quote["quote_id"]),
        ).json()

    with Server() as server:
        found = httpx.get(
            f"{server.url}/api/bookings/{booking['booking_id']}", headers=HEADERS
        )

    assert found.status_code == 200
    assert found.json()["total_price"] == 22000


def test_retry_after_a_restart_returns_the_booking():
    start = date.today() + timedelta(days=30)
    payload = {**GUEST, "room_id": "ROOM003", "guests": 2,
               "check_in": start.isoformat(),
               "check_out": (start + timedelta(days=1)).isoformat()}

    with Server() as server:
        quote = httpx.post(f"{server.url}/api/bookings/preview",
                           headers=HEADERS, json=payload).json()["quote"]
        body = confirmation(quote["quote_id"])
        first = httpx.post(f"{server.url}/api/bookings/confirm",
                           headers=HEADERS, json=body)

    with Server() as server:
        retry = httpx.post(f"{server.url}/api/bookings/confirm",
                           headers=HEADERS, json=body)

    assert retry.status_code == 200
    assert retry.json() == first.json()


# Migrations

def test_migrations_match_models_and_reverse_cleanly():
    config = alembic_config()

    command.check(config)  # fails if models and migrations differ
    db_session.get_engine().dispose()
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    command.check(config)


def test_downgrade_with_discarded_quotes_keeps_them_unusable(db):
    discarded, booked, pending = make_quote(), make_quote(), make_quote()
    with new_session() as session:
        booking_service.discard_quote(session, discarded)
    booking_id = confirm(booked)["booking"]["booking_id"]
    config = alembic_config()
    db.close()  # an open transaction would block the schema change
    db_session.get_engine().dispose()

    try:
        command.downgrade(config, "0002")

        assert status_of(db, discarded) == "expired"
        assert status_of(db, booked) == "consumed"
        assert status_of(db, pending) == "pending"
        assert db.get(Booking, booking_id).quote_id == booked
        with pytest.raises(IntegrityError):  # the old constraint is back
            db.execute(update(Quote).where(Quote.id == pending)
                       .values(status="discarded"))
    finally:
        db.close()
        command.upgrade(config, "head")

    command.check(config)
    assert "Quote not found or already used" in confirm(discarded)["error"]
    assert count(db, Booking) == 1
