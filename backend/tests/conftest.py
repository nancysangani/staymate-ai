import os
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from sqlalchemy import create_engine, delete, insert, make_url, select, text
from sqlalchemy.orm import Session

BACKEND = Path(__file__).resolve().parent.parent

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL") or dotenv_values(
    BACKEND / ".env"
).get("TEST_DATABASE_URL")

# Tests erase this database, so refuse anything not clearly a test database.
if not TEST_DATABASE_URL or not (
    make_url(TEST_DATABASE_URL).database or ""
).endswith("_test"):
    raise pytest.UsageError(
        "Set TEST_DATABASE_URL to a PostgreSQL database whose name ends in "
        "_test. See docs/database.md."
    )

os.environ["DATABASE_URL"] = TEST_DATABASE_URL

# Set before the app is imported, so a local .env cannot change test results.
os.environ["APP_ENV"] = "development"
os.environ["CORS_ALLOWED_ORIGINS"] = "http://example.com"
os.environ["HOTEL_TIMEZONE"] = "Asia/Kolkata"
os.environ["MAX_STAY_NIGHTS"] = "30"
os.environ["MAX_ADVANCE_DAYS"] = "365"
os.environ["MAX_BODY_BYTES"] = "65536"
os.environ["RATE_LIMIT_AUTH_FAILURES"] = "10"
os.environ["RATE_LIMIT_REQUESTS"] = "120"
os.environ["RATE_LIMIT_CONFIRMATIONS"] = "20"

from app.core import clock
from app.core.rate_limit import limiter
from app.db.models import Booking, Quote, RoomBlock, RoomType
from app.db.session import get_engine

# 11:30 on 1 January 2027 at the hotel. The dates used in tests are relative
# to this moment, not to the day the tests run.
FROZEN_NOW = datetime(2027, 1, 1, 6, 0, tzinfo=timezone.utc)


def alembic_config() -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.attributes["database_url"] = TEST_DATABASE_URL
    return config


@pytest.fixture(scope="session")
def seed_data():
    """Rebuild the test database with migrations and remember the seed rows."""
    admin = create_engine(TEST_DATABASE_URL)
    with admin.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    admin.dispose()

    command.upgrade(alembic_config(), "head")

    with get_engine().connect() as connection:
        return {
            model: [
                dict(row)
                for row in connection.execute(select(model.__table__)).mappings()
            ]
            for model in (RoomType, RoomBlock)
        }


@pytest.fixture(autouse=True)
def clean_database(seed_data):
    """Give every test the freshly migrated data."""
    with get_engine().begin() as connection:
        for model in (Booking, Quote, RoomBlock, RoomType):
            connection.execute(delete(model))
        for model, rows in seed_data.items():
            connection.execute(insert(model), rows)


@pytest.fixture(autouse=True)
def reset_rate_limits():
    limiter.clear()


@pytest.fixture
def db(clean_database):
    with Session(get_engine()) as session:
        yield session


@pytest.fixture(autouse=True)
def set_time(monkeypatch):
    """Freeze the clock. Call the returned function to move it."""
    from app.services import booking_service

    def set_now(moment: datetime) -> None:
        monkeypatch.setattr(clock, "utc_now", lambda: moment)
        monkeypatch.setattr(booking_service, "utc_now", lambda: moment)

    set_now(FROZEN_NOW)
    return set_now


def quote_details(quote_id: str) -> dict:
    """The details a confirmation must repeat. Placeholders if unknown."""
    if "\x00" not in quote_id:
        with Session(get_engine()) as session:
            quote = session.get(Quote, quote_id)
            if quote:
                return {
                    "room_id": quote.room_type_id,
                    "check_in": quote.check_in,
                    "check_out": quote.check_out,
                    "guests": quote.guests,
                }

    return {
        "room_id": "ROOM001",
        "check_in": date(2027, 3, 1),
        "check_out": date(2027, 3, 3),
        "guests": 2,
    }


def confirmation(quote_id: str, confirmed: bool = True) -> dict:
    """A JSON body for POST /api/bookings/confirm."""
    details = quote_details(quote_id)
    return {
        **details,
        "check_in": details["check_in"].isoformat(),
        "check_out": details["check_out"].isoformat(),
        "quote_id": quote_id,
        "guest_confirmed": confirmed,
    }
