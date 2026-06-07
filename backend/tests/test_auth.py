"""Auth tests: login, token validation, refresh, and role enforcement."""

from datetime import timedelta

from app.core.security import create_access_token

from tests.conftest import TEST_PASSWORD, access_token, login


def test_login_success(client, seed_users):
    r = login(client, "5260", TEST_PASSWORD)
    assert r.status_code == 200
    body = r.json()
    assert body["access_token"]
    assert body["refresh_token"]
    assert body["token_type"] == "bearer"


def test_login_wrong_password(client, seed_users):
    r = login(client, "5260", "wrong-password")
    assert r.status_code == 401


def test_login_unknown_user(client, seed_users):
    r = login(client, "0000", "whatever")
    assert r.status_code == 401


def test_me_without_token_is_unauthorized(client, seed_users):
    assert client.get("/me").status_code == 401


def test_me_with_valid_token(client, seed_users):
    token = access_token(client, "5260")
    r = client.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    body = r.json()
    assert body["personnel_id"] == "5260"
    assert body["role"] == "team_leader"
    assert "password_hash" not in body  # never leak the hash


def test_invalid_token_is_rejected(client, seed_users):
    r = client.get("/me", headers={"Authorization": "Bearer not.a.real.jwt"})
    assert r.status_code == 401


def test_expired_token_is_rejected(client, seed_users):
    # Token signed correctly but already expired.
    expired = create_access_token("1", expires_delta=timedelta(minutes=-1))
    r = client.get("/me", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401


def test_refresh_returns_new_tokens(client, seed_users):
    refresh_token = login(client, "5260", TEST_PASSWORD).json()["refresh_token"]
    r = client.post("/auth/refresh", json={"refresh_token": refresh_token})
    assert r.status_code == 200
    assert r.json()["access_token"]


def test_refresh_rejects_an_access_token(client, seed_users):
    # An access token must not be usable where a refresh token is expected.
    token = access_token(client, "5260")
    r = client.post("/auth/refresh", json={"refresh_token": token})
    assert r.status_code == 401


def test_access_token_rejected_as_credentials_must_be_access_type(client, seed_users):
    # A refresh token must not be accepted by get_current_user (which wants access).
    refresh_token = login(client, "5260", TEST_PASSWORD).json()["refresh_token"]
    r = client.get("/me", headers={"Authorization": f"Bearer {refresh_token}"})
    assert r.status_code == 401


def test_role_enforcement_allows_matching_role(client, seed_users):
    token = access_token(client, "1000")  # admin
    r = client.get("/_test/admin-only", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


def test_role_enforcement_blocks_other_roles(client, seed_users):
    token = access_token(client, "5260")  # team_leader
    r = client.get("/_test/admin-only", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403


def test_role_enforcement_requires_authentication(client, seed_users):
    assert client.get("/_test/logistics-only").status_code == 401
