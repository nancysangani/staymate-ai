"""Engine, sessions and transaction handling."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from alembic.script import ScriptDirectory
from sqlalchemy import URL, Engine, create_engine, make_url, text
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings

logger = logging.getLogger("staymate.database")

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"


LOCAL_DATABASE_HOSTS = {"localhost", "127.0.0.1", "::1"}


def connection_settings(raw_url: str, settings: Settings) -> tuple[URL, dict]:
    """The URL and TLS arguments used by the application and by Alembic."""
    url = make_url(raw_url)

    # Hosting providers give these forms. SQLAlchemy would pick psycopg 3 for
    # `postgresql://`, which is not installed.
    if url.drivername in ("postgres", "postgresql"):
        url = url.set(drivername="postgresql+psycopg2")

    if "sslmode" in url.query:  # an explicit choice in the URL wins
        return url, {}

    mode = settings.database_sslmode

    if mode is None and settings.is_production:
        host = url.host or url.query.get("host")
        # No host, or a path, means a local Unix socket.
        is_local = host is None or (
            isinstance(host, str)
            and (host in LOCAL_DATABASE_HOSTS or host.startswith("/"))
        )
        if not is_local:
            mode = "require"

    return url, {"sslmode": mode} if mode else {}


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    if settings.database_url is None:
        raise RuntimeError("DATABASE_URL is not set.")

    url, tls_args = connection_settings(
        settings.database_url.get_secret_value(), settings
    )

    return create_engine(
        url,
        isolation_level="READ COMMITTED",
        pool_pre_ping=True,
        pool_timeout=10,
        # Keeps guest details out of SQLAlchemy error messages and logs.
        hide_parameters=True,
        connect_args={
            **tls_args,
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
