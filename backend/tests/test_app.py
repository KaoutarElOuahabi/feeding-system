"""Smoke tests for the app factory. These run without a database connection."""

from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


def test_root_returns_ok() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_request_id_header_is_set() -> None:
    response = client.get("/")
    # Header echoed back by RequestIDMiddleware (Starlette lowercases header keys).
    assert "x-request-id" in response.headers
