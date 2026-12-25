import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import Settings
from app.db import session as db_session
from app.main import app

client = TestClient(app)


@pytest.fixture
def database_down(monkeypatch):
    broken = Settings(
        database_url="postgresql+psycopg2://u:hidden-pw@127.0.0.1:1/x_test"
    )
    monkeypatch.setattr(db_session, "get_settings", lambda: broken)
    db_session.get_engine.cache_clear()
    yield
    db_session.get_engine.cache_clear()


@pytest.fixture
def old_schema():
    def set_revision(revision):
        with db_session.get_engine().begin() as connection:
            connection.execute(
                text("UPDATE alembic_version SET version_num = :revision"),
                {"revision": revision},
            )

    set_revision("0001")
    yield
    set_revision(db_session.expected_revision())


def test_ready_when_database_is_migrated():
    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_database_outage_fails_readiness_but_not_liveness(database_down):
    ready = client.get("/health/ready")

    assert ready.status_code == 503
    assert ready.json() == {"status": "not_ready"}
    assert client.get("/health").status_code == 200


def test_old_schema_is_not_ready(old_schema):
    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}


def test_startup_refuses_an_old_schema(old_schema):
    with pytest.raises(RuntimeError, match="alembic upgrade head"):
        with TestClient(app):
            pass


def test_startup_succeeds_when_migrated():
    with TestClient(app) as started:
        assert started.get("/health/ready").status_code == 200
