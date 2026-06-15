"""App-level smoke tests: health endpoint, request-id header, error shape."""

from pathlib import Path

import pytest
from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)

_INDEX_HTML = (
    Path(__file__).resolve().parents[2] / "frontend" / "dist" / "index.html"
)
# The SPA catch-all only exists when the frontend is built.
_spa_built = pytest.mark.skipif(
    not _INDEX_HTML.is_file(), reason="frontend not built; SPA catch-all not mounted"
)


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
    # Unknown API paths keep the consistent {detail, code} JSON 404. (When the
    # frontend is built, the SPA catch-all serves index.html for non-API browser
    # routes, but an /api/* path must still fall through to the JSON 404.)
    r = client.get("/api/no-such-route")
    assert r.status_code == 404
    body = r.json()
    assert set(body) == {"detail", "code"}
    assert body["code"] == "not_found"


@_spa_built
def test_spa_fallback_serves_index_for_browser_routes() -> None:
    # A full-page refresh of a client-side route returns the SPA shell (HTML 200),
    # so React Router can render it instead of the server 404-ing.
    r = client.get("/stock-control")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]


@_spa_built
def test_spa_fallback_excludes_unknown_api_paths() -> None:
    r = client.get("/api/definitely-not-a-route")
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"
