import pytest
from conftest import confirmation
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.models import Quote
from app.main import app, create_app

client = TestClient(app)
TOKEN = "test-staymate-token"
HEADERS = {"x-staymate-token": TOKEN}

BOOKING = {
    "room_id": "ROOM003",
    "check_in": "2027-02-01",
    "check_out": "2027-02-03",
    "guests": 2,
    "guest_name": "Test Guest",
    "phone": "+91 98765 43210",
    "email": "guest@example.com",
}


@pytest.fixture(autouse=True)
def configure_test_token(monkeypatch):
    monkeypatch.setenv("STAYMATE_WEBHOOK_TOKEN", TOKEN)


# Authentication

PUBLIC_PATHS = {"/", "/health", "/health/ready"}


def test_every_route_except_public_ones_requires_a_token():
    checked = 0
    for path, operations in app.openapi()["paths"].items():
        if path in PUBLIC_PATHS:
            continue
        for method in operations:
            url = path.replace("{booking_id}", "STAY-X")
            assert client.request(method, url).status_code == 401, (method, path)
            checked += 1

    assert checked == 9


@pytest.mark.parametrize(
    "method,path", [("GET", "/api/agent/tools"), ("POST", "/api/agent/execute")]
)
def test_agent_endpoints_reject_wrong_token(method, path):
    response = client.request(method, path, headers={"x-staymate-token": "wrong"})

    assert response.status_code == 401


def test_agent_endpoints_accept_valid_token():
    tools = client.get("/api/agent/tools", headers=HEADERS)
    result = client.post(
        "/api/agent/execute",
        headers=HEADERS,
        json={"tool_name": "get_hotel_information"},
    )

    assert tools.status_code == result.status_code == 200
    assert result.json()["success"] is True


def test_non_ascii_token_is_rejected_not_crashed():
    response = client.get(
        "/api/hotel/info", headers={"x-staymate-token": b"caf\xe9"}
    )

    assert response.status_code == 401


def test_unknown_tool_name_is_not_echoed():
    response = client.post(
        "/api/agent/execute", headers=HEADERS, json={"tool_name": "my-secret"}
    )

    assert "my-secret" not in response.text


# Guest validation

@pytest.mark.parametrize(
    "field,value",
    [
        ("guest_name", "   "),
        ("guest_name", " A "),
        ("guest_name", "12345"),
        ("guest_name", "Bad\x00Name"),
        ("phone", "--------"),
        ("phone", "12 - 34 - 5"),
        ("phone", "0000000000"),
        ("phone", "1234567890123456"),
        ("email", "a" * 250 + "@example.com"),
    ],
)
def test_preview_rejects_bad_guest_details(field, value):
    response = client.post(
        "/api/bookings/preview", headers=HEADERS, json={**BOOKING, field: value}
    )

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]
    assert "input" not in response.json()["detail"][0]


@pytest.mark.parametrize("name", ["  Nisha Rao  ", "Li", "राम"])
def test_preview_accepts_and_trims_real_names(name, db):
    response = client.post(
        "/api/bookings/preview",
        headers=HEADERS,
        json={**BOOKING, "guest_name": name},
    )

    assert response.status_code == 200
    quote_id = response.json()["quote"]["quote_id"]
    assert db.get(Quote, quote_id).guest_name == name.strip()


# Booking lookup

def test_lookup_returns_no_personal_information():
    quote = client.post(
        "/api/bookings/preview", headers=HEADERS, json=BOOKING
    ).json()["quote"]
    booking = client.post(
        "/api/bookings/confirm",
        headers=HEADERS,
        json=confirmation(quote["quote_id"]),
    ).json()

    response = client.get(
        f"/api/bookings/{booking['booking_id']}", headers=HEADERS
    )

    assert response.status_code == 200
    assert set(response.json()) == {
        "booking_id", "status", "room_id", "room_name", "check_in",
        "check_out", "guests", "nights", "price_per_night", "total_price",
    }
    assert response.json()["total_price"] == 22000


# CORS and environments

def preflight(test_client, origin):
    return test_client.options(
        "/api/hotel/info",
        headers={"origin": origin, "access-control-request-method": "GET"},
    )


def test_cors_allows_only_configured_origins():
    production = TestClient(
        create_app(
            Settings(app_env="production", cors_allowed_origins="https://hotel.example")
        )
    )

    allowed = preflight(production, "https://hotel.example")
    blocked = preflight(production, "https://evil.example")

    assert allowed.headers["access-control-allow-origin"] == "https://hotel.example"
    assert "access-control-allow-origin" not in blocked.headers


def test_production_defaults_allow_no_origins():
    settings = Settings(app_env="production", cors_allowed_origins=None)

    assert settings.cors_origins == []


def test_production_rejects_wildcard_origin():
    with pytest.raises(ValueError, match="Wildcard"):
        Settings(app_env="production", cors_allowed_origins="*")


def test_unset_app_env_means_production(monkeypatch):
    monkeypatch.delenv("APP_ENV")

    assert Settings().is_production


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_api_docs_exist_only_in_development(path):
    production = TestClient(create_app(Settings(app_env="production")))

    assert production.get(path).status_code == 404
    assert client.get(path).status_code == 200


def test_time_zone_works_without_system_database(monkeypatch):
    from datetime import timedelta
    from zoneinfo import ZoneInfoNotFoundError

    from app.core import config

    def missing(name):
        raise ZoneInfoNotFoundError(name)

    monkeypatch.setattr(config, "ZoneInfo", missing)

    assert Settings().hotel_tz.utcoffset(None) == timedelta(hours=5, minutes=30)
    with pytest.raises(ValueError):
        Settings(hotel_timezone="Europe/Paris")


def test_unknown_time_zone_is_rejected():
    with pytest.raises(ValueError):
        Settings(hotel_timezone="Not/AZone")
