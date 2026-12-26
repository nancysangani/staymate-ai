"""Startup safety, shared proxy addresses, database TLS and packaging."""

import json

import pytest
from conftest import BACKEND
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.session import connection_settings
from app.main import app, create_app

STRONG = "k" * 43
client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)


def production():
    return create_app(Settings(app_env="production"))


# Startup


@pytest.mark.parametrize("token", [None, "", "   ", "short-secret", "x" * 31])
def test_production_refuses_to_start_without_a_strong_token(monkeypatch, token):
    if token is None:
        monkeypatch.delenv("STAYMATE_WEBHOOK_TOKEN", raising=False)
    else:
        monkeypatch.setenv("STAYMATE_WEBHOOK_TOKEN", token)

    with pytest.raises(RuntimeError, match="STAYMATE_WEBHOOK_TOKEN") as failure:
        with TestClient(production()):
            pass

    if token and token.strip():
        assert token not in str(failure.value)


def test_production_starts_with_a_strong_token(monkeypatch):
    monkeypatch.setenv("STAYMATE_WEBHOOK_TOKEN", STRONG)

    with TestClient(production()) as started:
        assert started.get("/health/ready").status_code == 200


def test_development_starts_without_a_token(monkeypatch):
    monkeypatch.delenv("STAYMATE_WEBHOOK_TOKEN", raising=False)

    with TestClient(app) as started:
        assert started.get("/health").status_code == 200
        assert started.get("/api/hotel/info").status_code == 503


@pytest.mark.parametrize("value", ["*", "0.0.0.0/0", "10.0.0.1, ::/0"])
def test_production_refuses_to_trust_every_proxy(monkeypatch, value):
    monkeypatch.setenv("STAYMATE_WEBHOOK_TOKEN", STRONG)
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", value)

    with pytest.raises(RuntimeError, match="FORWARDED_ALLOW_IPS"):
        with TestClient(production()):
            pass


# Shared proxy address


def test_attacker_behind_the_same_proxy_cannot_lock_out_the_agent(monkeypatch):
    monkeypatch.setenv("STAYMATE_WEBHOOK_TOKEN", STRONG)
    proxy = TestClient(app, client=("10.0.0.5", 4000))
    wrong = {"x-staymate-token": "guess"}
    right = {"x-staymate-token": STRONG}

    codes = [
        proxy.get("/api/hotel/info", headers=wrong).status_code
        for _ in range(100)
    ]

    assert codes == [401] * 10 + [429] * 90
    assert proxy.get("/api/hotel/info", headers=right).status_code == 200


# Database connection

REMOTE = "postgresql+psycopg2://u:p@db.example.com:5432/x"


def resolve(url, **settings):
    return connection_settings(url, Settings(**settings))


@pytest.mark.parametrize(
    "url",
    [
        REMOTE,
        "postgresql://u:p@10.1.2.3/x",
        "postgresql://u:p@/x?host=db.example.com",
    ],
)
def test_remote_database_requires_tls_in_production(url):
    assert resolve(url, app_env="production")[1] == {"sslmode": "require"}


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://u:p@localhost/x",
        "postgresql://u:p@127.0.0.1:5432/x",
        "postgresql://u:p@[::1]/x",
        "postgresql://u:p@/x",
        "postgresql://u:p@/x?host=/var/run/postgresql",
    ],
)
def test_local_database_is_left_alone(url):
    assert resolve(url, app_env="production")[1] == {}


def test_development_does_not_force_tls():
    assert resolve(REMOTE, app_env="development")[1] == {}


def test_explicit_tls_choices_are_respected():
    url, args = resolve(
        REMOTE + "?sslmode=verify-full", app_env="production",
        database_sslmode="disable",
    )

    assert args == {}
    assert url.query["sslmode"] == "verify-full"
    assert resolve(
        REMOTE, app_env="production", database_sslmode="disable"
    )[1] == {"sslmode": "disable"}


@pytest.mark.parametrize("scheme", ["postgres", "postgresql"])
def test_provider_url_forms_use_the_installed_driver(scheme):
    url, _ = resolve(f"{scheme}://u:secret@host/x")

    assert url.drivername == "postgresql+psycopg2"
    assert url.password == "secret"


# Packaging


def test_dockerfile_pins_python_and_starts_one_quiet_worker():
    lines = (BACKEND / "Dockerfile").read_text().splitlines()
    command = json.loads(
        next(line for line in lines if line.startswith("CMD "))[4:]
    )[-1]

    assert "FROM python:3.13.18-slim-bookworm" in lines
    assert "USER staymate" in lines
    assert "${PORT:-8000}" in command
    assert "--workers 1" in command
    assert "--no-access-log" in command
    assert "forwarded-allow-ips" not in command


def test_secrets_are_kept_out_of_the_build():
    ignored = (BACKEND / ".dockerignore").read_text().splitlines()

    assert {"**/.env", "**/.env.*"} <= set(ignored)
    assert "requirements.txt" not in (BACKEND / "Dockerfile").read_text()
