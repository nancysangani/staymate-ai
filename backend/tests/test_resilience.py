"""Locks, dropped connections, ID collisions and database failures."""

import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import UUID

import pytest
from conftest import confirmation, quote_details
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DataError, IntegrityError, InterfaceError
from sqlalchemy.orm import Session

from app.db.models import Booking, Quote, RoomType
from app.db.session import get_engine, transaction
from app.main import app
from app.services import booking_service

client = TestClient(app, raise_server_exceptions=False)
TOKEN = "test-staymate-token"
HEADERS = {"x-staymate-token": TOKEN}
STAY = {"room_id": "ROOM001", "check_in": "2027-03-01", "check_out": "2027-03-03",
        "guests": 2, "guest_name": "Test Guest", "phone": "+91 98765 43210"}


@pytest.fixture(autouse=True)
def configure_test_token(monkeypatch):
    monkeypatch.setenv("STAYMATE_WEBHOOK_TOKEN", TOKEN)


def preview():
    return client.post("/api/bookings/preview", headers=HEADERS, json=STAY)


def make_quote():
    return preview().json()["quote"]["quote_id"]


def confirm(quote_id):
    return client.post("/api/bookings/confirm", headers=HEADERS,
                       json=confirmation(quote_id))


def bookings(db):
    db.rollback()
    return db.scalar(select(func.count()).select_from(Booking))


def fixed_ids(monkeypatch, *characters):
    """Make the next random IDs predictable."""
    values = iter(UUID(character * 32) for character in characters)
    monkeypatch.setattr(booking_service, "uuid4", lambda: next(values))


def test_preview_is_not_blocked_by_a_running_confirmation(monkeypatch):
    quote_id = make_quote()
    locked, release = Event(), Event()
    real_check = booking_service._room_problem
    calls = []

    def pause_first_call(*args):
        calls.append(1)
        if len(calls) == 1:  # the confirmation, which now holds its locks
            locked.set()
            release.wait(10)
        return real_check(*args)

    monkeypatch.setattr(booking_service, "_room_problem", pause_first_call)

    with ThreadPoolExecutor(1) as pool:
        running = pool.submit(confirm, quote_id)
        try:
            assert locked.wait(5)
            assert preview().status_code == 200
            assert not running.done()
        finally:
            release.set()

        assert running.result(timeout=5).status_code == 200


def test_connection_lost_during_confirmation_is_503_and_retryable(db):
    quote_id = make_quote()
    db.get(RoomType, "ROOM001", with_for_update=True)  # make confirm wait

    waiting = text(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
        "WHERE datname = current_database() AND wait_event_type = 'Lock' "
        "AND pid <> pg_backend_pid()"
    )

    with ThreadPoolExecutor(1) as pool:
        running = pool.submit(confirm, quote_id)

        with get_engine().connect().execution_options(
            isolation_level="AUTOCOMMIT"
        ) as admin:
            for _ in range(100):
                if admin.execute(waiting).all():
                    break
                time.sleep(0.05)

        response = running.result(timeout=10)

    db.rollback()

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "service_unavailable"
    assert bookings(db) == 0
    assert confirm(quote_id).status_code == 200
    assert bookings(db) == 1


def test_failed_rollback_keeps_the_original_error(monkeypatch):
    with Session(get_engine()) as session:
        def fail():
            raise InterfaceError("rollback", {}, Exception("closed"))

        monkeypatch.setattr(session, "rollback", fail)

        with pytest.raises(ValueError, match="original"):
            with transaction(session):
                raise ValueError("original")


@pytest.mark.parametrize(
    "error,status",
    [
        (InterfaceError("q", {}, Exception("x")), 503),
        (DataError("q", {}, Exception("x"), connection_invalidated=True), 503),
        (DataError("q", {}, Exception("secret-value")), 500),
    ],
)
def test_database_errors_map_to_safe_responses(monkeypatch, error, status):
    from app.api import booking as booking_api

    def fail(*args):
        raise error

    monkeypatch.setattr(booking_api, "booking_lookup_tool", fail)

    response = client.get("/api/bookings/STAY-X", headers=HEADERS)

    assert response.status_code == status
    assert "secret-value" not in response.text


def test_agent_route_reports_an_outage_as_503(monkeypatch):
    from app.agents import tool_registry

    def fail(session):
        raise InterfaceError("q", {}, Exception("x"))

    monkeypatch.setitem(tool_registry.TOOL_FUNCTIONS, "get_room_information", fail)

    response = client.post("/api/agent/execute", headers=HEADERS,
                           json={"tool_name": "get_room_information"})

    assert response.status_code == 503


@pytest.mark.parametrize("change", [str.lower, str.title])
def test_booking_lookup_ignores_letter_case(change):
    booking_id = confirm(make_quote()).json()["booking_id"]

    response = client.get(f"/api/bookings/{change(booking_id)}", headers=HEADERS)

    assert response.json()["booking_id"] == booking_id


def test_id_lengths():
    quote_id = make_quote()

    assert len(quote_id) == len("QUOTE-") + 16
    assert len(confirm(quote_id).json()["booking_id"]) == len("STAY-") + 8


def test_quote_id_collision_picks_another_id(monkeypatch):
    fixed_ids(monkeypatch, "a", "a", "b")

    assert make_quote() == "QUOTE-" + "A" * 16
    assert make_quote() == "QUOTE-" + "B" * 16


def test_booking_id_collision_picks_another_id(monkeypatch, db):
    quotes = [make_quote(), make_quote()]
    fixed_ids(monkeypatch, "a", "a", "b")

    assert confirm(quotes[0]).json()["booking_id"] == "STAY-" + "A" * 8
    assert confirm(quotes[1]).json()["booking_id"] == "STAY-" + "B" * 8
    assert db.get(Quote, quotes[1]).status == "consumed"


def test_repeated_collisions_fail_and_roll_back(monkeypatch, db):
    first, second = make_quote(), make_quote()
    fixed_ids(monkeypatch, *"a" * 6)
    confirm(first)

    with Session(get_engine()) as session, pytest.raises(IntegrityError):
        booking_service.confirm_booking(
            session, second, True, **quote_details(second)
        )

    assert bookings(db) == 1
    assert db.get(Quote, second).status == "pending"


def test_connection_safety_settings_are_applied(db):
    value = db.execute(text("SHOW idle_in_transaction_session_timeout")).scalar()

    assert value == "15s"
