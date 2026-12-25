"""Engine, sessions and transaction handling."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from app.core.config import get_settings

logger = logging.getLogger("staymate.database")

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"


@lru_cache
def get_engine() -> Engine:
    url = get_settings().database_url
    if url is None:
        raise RuntimeError("DATABASE_URL is not set.")

    return create_engine(
        url.get_secret_value(),
        isolation_level="READ COMMITTED",
        pool_pre_ping=True,
        pool_timeout=10,
        # Keeps guest details out of SQLAlchemy error messages and logs.
        hide_parameters=True,
        connect_args={
            "connect_timeout": 5,
            "client_encoding": "utf8",
            # Fail instead of waiting for ever on a lock or a slow query.
            "options": (
                "-c lock_timeout=5000 -c statement_timeout=10000 "
                # Releases the locks of a transaction that has stalled.
                "-c idle_in_transaction_session_timeout=15000"
            ),
            # Notice a silently dropped network connection.
            "keepalives": 1,
            "keepalives_idle": 30,
            "keepalives_interval": 10,
            "keepalives_count": 3,
        },
    )


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request."""
    with Session(get_engine()) as session:
        yield session


@contextmanager
def transaction(session: Session) -> Iterator[None]:
    """Commit on success and roll back on any error."""
    try:
        yield
        session.commit()
    except BaseException:
        try:
            session.rollback()
        except Exception:
            # On a dead connection, keep the original error.
            logger.warning("Rollback failed", exc_info=True)
        raise


@lru_cache
def expected_revision() -> str:
    """The newest migration shipped with this code."""
    return ScriptDirectory(str(MIGRATIONS)).get_current_head()


def check_database() -> None:
    """Raise unless the database answers and is at the expected migration."""
    with get_engine().connect() as connection:
        connection.execute(text("SET LOCAL statement_timeout = 2000"))
        revision = connection.scalar(text("SELECT version_num FROM alembic_version"))

    if revision != expected_revision():
        raise RuntimeError("Database schema does not match the code.")


def verify_database() -> None:
    """Fail at startup if the database is unreachable or not migrated."""
    try:
        check_database()
    except Exception as error:
        # The original message can contain connection details.
        raise RuntimeError(
            "Database check failed "
            f"({type(error).__name__}). Check DATABASE_URL, that PostgreSQL "
            "is running, and run: python -m alembic upgrade head"
        ) from None
