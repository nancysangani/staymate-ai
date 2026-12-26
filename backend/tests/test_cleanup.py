import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from conftest import BACKEND, FROZEN_NOW, quote_details
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Booking, Quote
from app.db.session import get_engine
from app.maintenance import cleanup
from app.services import booking_service

TODAY = date(2027, 1, 1)
SECOND = timedelta(seconds=1)


def stay_values(check_out=date(2027, 3, 3)):
    return dict(
        room_type_id="ROOM001", check_in=check_out - timedelta(days=2),
        check_out=check_out, guests=2, guest_name="Private Person",
        phone="+91 98765 43210", email="private@example.com",
        price_per_night=4500, created_at=FROZEN_NOW,
    )


def add_quote(db, quote_id, status, age):
    """A quote that expired `age` ago."""
    db.add(Quote(id=quote_id, status=status, expires_at=FROZEN_NOW - age,
                 **stay_values()))
    db.commit()


def add_booking(db, booking_id, check_out=date(2027, 3, 3), quote_id=None):
    db.add(Booking(id=booking_id, status="confirmed", quote_id=quote_id,
                   **stay_values(check_out)))
    db.commit()


def quote_ids(db):
    db.rollback()
    return set(db.scalars(select(Quote.id)))


def booking(db, booking_id):
    db.rollback()
    return db.get(Booking, booking_id)


@pytest.mark.parametrize("status", ["pending", "expired", "price_changed", "discarded"])
def test_unused_quotes_are_deleted_after_24_hours(db, status):
    add_quote(db, "OLD", status, timedelta(hours=24))
    add_quote(db, "NEW", status, timedelta(hours=24) - SECOND)

    counts = cleanup.run_cleanup(db)

    assert counts["unused_quotes_deleted"] == 1
    assert quote_ids(db) == {"NEW"}


def test_used_quotes_are_kept_for_7_days_and_bookings_remain(db):
    add_quote(db, "OLD", "consumed", timedelta(days=7))
    add_quote(db, "NEW", "consumed", timedelta(days=7) - SECOND)
    add_booking(db, "STAY-OLD", quote_id="OLD")

    counts = cleanup.run_cleanup(db)

    assert counts["used_quotes_deleted"] == 1
    assert quote_ids(db) == {"NEW"}
    assert booking(db, "STAY-OLD").quote_id is None
    assert booking(db, "STAY-OLD").guest_name == "Private Person"


def test_guest_details_are_removed_90_days_after_check_out(db):
    add_booking(db, "STAY-OLD", TODAY - timedelta(days=90))
    add_booking(db, "STAY-NEW", TODAY - timedelta(days=89))

    counts = cleanup.run_cleanup(db)

    assert counts["bookings_anonymised"] == 1
    old = booking(db, "STAY-OLD")
    assert (old.guest_name, old.phone, old.email) == ("Removed", "", None)
    assert old.price_per_night == 4500
    assert booking(db, "STAY-NEW").guest_name == "Private Person"


def test_dry_run_changes_nothing_and_a_second_run_finds_nothing(db):
    add_quote(db, "OLD", "pending", timedelta(days=30))
    add_booking(db, "STAY-OLD", TODAY - timedelta(days=200))

    dry = cleanup.run_cleanup(db, dry_run=True)

    assert quote_ids(db) == {"OLD"}
    assert booking(db, "STAY-OLD").guest_name == "Private Person"
    assert cleanup.run_cleanup(db) == dry
    assert set(cleanup.run_cleanup(db).values()) == {0}


def test_cleanup_works_through_several_batches(monkeypatch, db):
    monkeypatch.setattr(cleanup, "BATCH_SIZE", 2)
    for number in range(5):
        add_quote(db, f"Q{number}", "pending", timedelta(days=2))

    assert cleanup.run_cleanup(db)["unused_quotes_deleted"] == 5
    assert quote_ids(db) == set()


def test_quote_in_use_is_skipped(db):
    add_quote(db, "BUSY", "pending", timedelta(days=2))
    add_quote(db, "IDLE", "pending", timedelta(days=2))

    with Session(get_engine()) as other:
        other.get(Quote, "BUSY", with_for_update=True)

        assert cleanup.run_cleanup(db)["unused_quotes_deleted"] == 1

    assert quote_ids(db) == {"BUSY"}


def test_anonymise_on_request_removes_booking_and_quote_details(db):
    add_quote(db, "Q1", "consumed", SECOND)
    add_booking(db, "STAY-ONE", quote_id="Q1")

    assert cleanup.anonymise_booking(db, "stay-one") is True

    assert booking(db, "STAY-ONE").guest_name == "Removed"
    assert quote_ids(db) == set()
    result = booking_service.confirm_booking(
        db, "Q1", True, **quote_details("Q1")
    )
    assert result["success"] is False
    assert db.scalar(select(func.count()).select_from(Booking)) == 1


def test_anonymise_unknown_booking(db):
    assert cleanup.anonymise_booking(db, "STAY-NOPE") is False


def run_command(*arguments, **environment):
    return subprocess.run(
        [sys.executable, "-m", "app.maintenance.cleanup", *arguments],
        cwd=BACKEND, env={**os.environ, **environment},
        capture_output=True, text=True, timeout=60,
    )


def test_command_prints_counts_without_guest_details(db):
    add_booking(db, "STAY-ONE")

    result = run_command("--dry-run")

    assert result.returncode == 0
    assert "unused_quotes_deleted: 0" in result.stdout
    assert "Private" not in result.stdout + result.stderr


def test_command_failure_hides_connection_details():
    result = run_command(
        DATABASE_URL="postgresql+psycopg2://u:hidden-pw@127.0.0.1:1/x_test"
    )

    assert result.returncode == 1
    assert "Cleanup failed" in result.stderr
    assert "hidden-pw" not in result.stdout + result.stderr


def test_sql_errors_do_not_include_parameters(db):
    add_booking(db, "STAY-ONE")

    with pytest.raises(IntegrityError) as failure:
        with Session(get_engine()) as other:
            other.add(Booking(id="STAY-ONE", status="confirmed", **stay_values()))
            other.commit()

    assert "Private Person" not in str(failure.value)


def test_compose_keeps_guest_details_out_of_database_logs():
    compose = (Path(BACKEND).parent / "docker-compose.yml").read_text()

    assert "log_min_error_statement=panic" in compose
    assert "log_error_verbosity=terse" in compose
    assert "log_parameter_max_length_on_error=0" in compose
