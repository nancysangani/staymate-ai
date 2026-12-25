import io
import json
import logging

import pytest
from fastapi.testclient import TestClient

from app.api import booking as booking_api
from app.core.logging import JsonFormatter
from app.main import app
from app.tools import booking_tools, hotel_tools

client = TestClient(app)

TOKEN = "test-staymate-token"
AUTH_HEADERS = {"x-staymate-token": TOKEN}
SECRET = "secret-password-123"


@pytest.fixture(autouse=True)
def configure_test_token(monkeypatch):
    monkeypatch.setenv("STAYMATE_WEBHOOK_TOKEN", TOKEN)


@pytest.fixture
def log_output():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("staymate")
    logger.addHandler(handler)
    yield stream
    logger.removeHandler(handler)


def entries(stream):
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def assert_error(response, status_code, code):
    assert response.status_code == status_code
    body = response.json()
    assert "detail" in body
    assert body["error"]["code"] == code
    assert body["error"]["request_id"] == response.headers["x-request-id"]


def raise_secret(*args, **kwargs):
    raise RuntimeError(f"database failed: {SECRET}")


def test_unauthorized_error_format():
    response = client.get("/api/hotel/info")

    assert_error(response, 401, "unauthorized")
    assert response.json()["detail"] == "Invalid or missing API token."


def test_unconfigured_token_error_format(monkeypatch):
    monkeypatch.delenv("STAYMATE_WEBHOOK_TOKEN")

    assert_error(client.get("/api/hotel/info"), 503, "service_unavailable")


def test_unknown_route_error_format():
    assert_error(client.get("/nope"), 404, "not_found")


def test_method_not_allowed_keeps_allow_header():
    response = client.delete("/health")

    assert_error(response, 405, "method_not_allowed")
    assert response.headers["allow"] == "GET"


def test_validation_error_does_not_echo_input():
    response = client.post(
        "/api/bookings/preview",
        headers=AUTH_HEADERS,
        json={"email": SECRET, "phone": SECRET},
    )

    assert_error(response, 422, "validation_error")
    assert SECRET not in response.text
    assert all(
        set(item) == {"type", "loc", "msg"} for item in response.json()["detail"]
    )


def test_malformed_json_returns_validation_error():
    response = client.post(
        "/api/bookings/preview",
        headers={**AUTH_HEADERS, "content-type": "application/json"},
        content="{not json",
    )

    assert_error(response, 422, "validation_error")


@pytest.mark.parametrize("error_class", [RuntimeError, ValueError, KeyError])
def test_unexpected_error_is_hidden_from_client_and_logs(
    monkeypatch, log_output, error_class
):
    def fail(*args, **kwargs):
        raise error_class(SECRET)

    monkeypatch.setattr(booking_api, "booking_lookup_tool", fail)

    response = client.get("/api/bookings/STAY-PRIVATE1", headers=AUTH_HEADERS)

    assert_error(response, 500, "internal_error")
    assert SECRET not in response.text

    output = log_output.getvalue()
    assert SECRET not in output
    assert TOKEN not in output
    assert "STAY-PRIVATE1" not in output

    logged = entries(log_output)
    assert logged[0]["exception_type"] == error_class.__name__
    assert logged[0]["stack"]
    assert logged[0]["request_id"] == response.headers["x-request-id"]


def test_internal_value_error_in_preview_is_not_returned(monkeypatch):
    def fail(**kwargs):
        raise ValueError(SECRET)

    monkeypatch.setattr(booking_tools, "preview_booking", fail)

    response = client.post(
        "/api/bookings/preview",
        headers=AUTH_HEADERS,
        json={
            "room_id": "ROOM001",
            "check_in": "2027-07-01",
            "check_out": "2027-07-02",
            "guests": 1,
            "guest_name": "Test Guest",
            "phone": "+91 9999999999",
        },
    )

    assert_error(response, 500, "internal_error")
    assert SECRET not in response.text


def test_server_error_includes_cors_headers(monkeypatch):
    monkeypatch.setattr(booking_api, "booking_lookup_tool", raise_secret)

    response = client.get(
        "/api/bookings/STAY-X",
        headers={**AUTH_HEADERS, "origin": "http://example.com"},
    )

    assert response.status_code == 500
    assert "access-control-allow-origin" in response.headers


def test_access_log_uses_route_template(log_output):
    client.get("/api/bookings/STAY-PRIVATE2", headers=AUTH_HEADERS)

    entry = entries(log_output)[-1]
    assert entry["route"] == "/api/bookings/{booking_id}"
    assert entry["status_code"] == 404
    assert "STAY-PRIVATE2" not in log_output.getvalue()


def test_agent_tool_failure_is_logged_without_message(monkeypatch, log_output):
    monkeypatch.setattr(hotel_tools, "get_available_rooms", raise_secret)

    response = client.post(
        "/api/agent/execute",
        headers=AUTH_HEADERS,
        json={
            "tool_name": "check_room_availability",
            "arguments": {
                "check_in": "2027-07-01",
                "check_out": "2027-07-02",
                "guests": 1,
            },
        },
    )

    # Existing contract: tool failures are reported in a 200 response.
    assert response.status_code == 200
    assert response.json()["success"] is False
    assert SECRET not in response.text
    assert SECRET not in log_output.getvalue()
    assert entries(log_output)[0]["tool_name"] == "check_room_availability"


def test_agent_tool_rejects_badly_formatted_date(db):
    result = hotel_tools.room_availability_tool(db, "bad", "2027-07-02", 1)

    assert result == {
        "success": False,
        "error": "Dates must use the YYYY-MM-DD format.",
    }


def test_successful_response_body_is_unchanged():
    response = client.get("/health")

    assert response.json() == {"status": "healthy"}
    assert response.headers["x-request-id"]
