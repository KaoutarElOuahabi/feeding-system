"""App-level smoke tests: health endpoint, request-id header, error shape."""

from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


def test_health_returns_service_version_and_db() -> None:
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["service"]
    assert body["version"]
    assert body["db"] == "ok"


def test_request_id_header_is_set() -> None:
    r = client.get("/health")
    assert "x-request-id" in r.headers


def test_error_shape_on_401() -> None:
    # No token -> consistent {detail, code} error body.
    r = client.get("/me")
    assert r.status_code == 401
    body = r.json()
    assert set(body) == {"detail", "code"}
    assert body["code"] == "unauthorized"


def test_error_shape_on_404() -> None:
    r = client.get("/no-such-route")
    assert r.status_code == 404
    body = r.json()
    assert set(body) == {"detail", "code"}
    assert body["code"] == "not_found"
