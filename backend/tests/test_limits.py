import pytest
from conftest import confirmation
from fastapi.testclient import TestClient

from app.core import rate_limit
from app.main import app

client = TestClient(app)
TOKEN = "test-staymate-token"
HEADERS = {"x-staymate-token": TOKEN}
WRONG = {"x-staymate-token": "wrong"}
LIMIT = 65_536


@pytest.fixture(autouse=True)
def configure_test_token(monkeypatch):
    monkeypatch.setenv("STAYMATE_WEBHOOK_TOKEN", TOKEN)


@pytest.fixture
def move_time(monkeypatch):
    current = [1000.0]
    monkeypatch.setattr(rate_limit, "now", lambda: current[0])

    def move(seconds):
        current[0] += seconds

    return move


def get(headers=HEADERS, **extra):
    return client.get("/api/hotel/info", headers={**headers, **extra})


def confirm():
    return client.post("/api/bookings/confirm", headers=HEADERS,
                       json=confirmation("QUOTE-NONE"))


def assert_limited(response, retry_after="60"):
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "rate_limited"
    assert response.headers["retry-after"] == retry_after


def test_wrong_tokens_are_limited_after_ten_attempts(move_time):
    assert [get(WRONG).status_code for _ in range(10)] == [401] * 10

    assert_limited(get(WRONG))
    assert_limited(get({}))  # a missing token counts too
    assert get(HEADERS).status_code == 200  # a shared proxy is not locked out

    move_time(60)
    assert get(WRONG).status_code == 401


def test_forwarded_header_cannot_reset_the_count(move_time):
    for number in range(10):
        get(WRONG, **{"x-forwarded-for": f"10.0.0.{number}"})

    assert_limited(get(WRONG, **{"x-forwarded-for": "10.0.1.1"}))


def test_addresses_are_counted_separately(move_time):
    other = TestClient(app, client=("203.0.113.9", 5000))
    for _ in range(10):
        get(WRONG)

    assert other.get("/api/hotel/info", headers=HEADERS).status_code == 200


def test_authenticated_requests_are_limited(move_time):
    assert {get().status_code for _ in range(120)} == {200}

    move_time(45)
    assert_limited(get(), retry_after="15")

    move_time(15)  # refused requests did not extend the block
    assert get().status_code == 200


def test_confirmations_have_a_tighter_limit(move_time):
    assert {confirm().status_code for _ in range(20)} == {400}

    assert_limited(confirm())
    assert get().status_code == 200  # other requests still work


def test_public_paths_are_not_limited(move_time):
    assert {client.get("/health").status_code for _ in range(200)} == {200}


def test_idle_keys_are_forgotten(monkeypatch, move_time):
    monkeypatch.setattr(rate_limit, "MAX_KEYS", 2)
    window = rate_limit.SlidingWindow()
    window.hit("a", 1)
    window.hit("b", 1)
    move_time(61)
    window.hit("c", 1)

    assert list(window._events) == ["c"]


def post(content, headers=HEADERS):
    return client.post("/api/bookings/preview", content=content,
                       headers={**headers, "content-type": "application/json"})


@pytest.mark.parametrize("headers", [HEADERS, {}])
def test_large_body_is_rejected(headers):
    response = post(b"x" * (LIMIT + 1), headers)

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"
    assert response.headers["x-request-id"]


def test_large_body_without_content_length_is_rejected():
    chunks = (b"x" * 1024 for _ in range(65))

    assert post(chunks).status_code == 413


def test_body_at_the_limit_is_passed_on():
    # Reaches validation, which rejects it for its content instead.
    body = b'{"room_id":"' + b"x" * (LIMIT - 14) + b'"}'

    assert len(body) == LIMIT
    assert post(body).status_code == 422
