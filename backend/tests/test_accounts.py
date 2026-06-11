"""Stage D — signup, approval lifecycle, and admin user management."""

from fastapi.testclient import TestClient

from tests.conftest import TEST_PASSWORD, access_token, login

SIGNUP_PW = "Signup123!"


def _auth(client: TestClient, personnel_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token(client, personnel_id)}"}


def _signup(client: TestClient, pid="3001", role="team_leader"):
    return client.post(
        "/auth/signup",
        json={
            "personnel_id": pid,
            "full_name": f"New {pid}",
            "password": SIGNUP_PW,
            "role": role,
        },
    )


# --- signup -----------------------------------------------------------------
def test_signup_creates_pending_account(client, seed_users):
    r = _signup(client)
    assert r.status_code == 201
    assert r.json()["status"] == "pending"


def test_pending_user_cannot_log_in(client, seed_users):
    _signup(client)
    r = login(client, "3001", SIGNUP_PW)
    assert r.status_code == 403
    assert "pending" in r.json()["detail"].lower()


def test_signup_rejects_admin_role(client, seed_users):
    r = _signup(client, role="admin")
    assert r.status_code == 422


def test_signup_rejects_short_password(client, seed_users):
    r = client.post(
        "/auth/signup",
        json={"personnel_id": "3009", "full_name": "X", "password": "short", "role": "manager"},
    )
    assert r.status_code == 422


def test_signup_duplicate_personnel_id(client, seed_users):
    _signup(client, pid="3002")
    r = _signup(client, pid="3002")
    assert r.status_code == 409


# --- approval lifecycle -----------------------------------------------------
def _user_id(client, personnel_id: str) -> int:
    users = client.get("/admin/users", headers=_auth(client, "1000")).json()
    return next(u["id"] for u in users if u["personnel_id"] == personnel_id)


def test_admin_approves_then_user_can_log_in(client, seed_users):
    _signup(client, pid="3003")
    uid = _user_id(client, "3003")
    r = client.patch(
        f"/admin/users/{uid}", json={"status": "active"}, headers=_auth(client, "1000")
    )
    assert r.status_code == 200
    assert r.json()["status"] == "active"
    assert login(client, "3003", SIGNUP_PW).status_code == 200


def test_admin_rejects_signup(client, seed_users):
    _signup(client, pid="3004")
    uid = _user_id(client, "3004")
    client.patch(f"/admin/users/{uid}", json={"status": "rejected"}, headers=_auth(client, "1000"))
    r = login(client, "3004", SIGNUP_PW)
    assert r.status_code == 403
    assert "not approved" in r.json()["detail"].lower()


# --- admin user management --------------------------------------------------
def test_admin_lists_users_with_status_and_lines(client, seed_users, catalog):
    body = client.get("/admin/users", headers=_auth(client, "1000")).json()
    by_pid = {u["personnel_id"]: u for u in body}
    assert by_pid["1000"]["role"] == "admin"
    assert by_pid["5260"]["status"] == "active"
    assert "lines" in by_pid["5260"]


def test_admin_creates_account_directly_active(client, seed_users):
    r = client.post(
        "/admin/users",
        json={
            "personnel_id": "4001",
            "full_name": "Direct Hire",
            "password": SIGNUP_PW,
            "role": "procurement",
        },
        headers=_auth(client, "1000"),
    )
    assert r.status_code == 201
    assert r.json()["status"] == "active"
    assert login(client, "4001", SIGNUP_PW).status_code == 200


def test_admin_changes_role(client, seed_users):
    uid = _user_id(client, "5260")
    r = client.patch(
        f"/admin/users/{uid}", json={"role": "procurement"}, headers=_auth(client, "1000")
    )
    assert r.status_code == 200
    assert r.json()["role"] == "procurement"


def test_admin_deactivates_user_blocks_login_and_existing_token(client, seed_users):
    # Get a working token first, then deactivate.
    token = access_token(client, "9001")  # logistics
    uid = _user_id(client, "9001")
    client.patch(f"/admin/users/{uid}", json={"is_active": False}, headers=_auth(client, "1000"))

    # Fresh login is blocked...
    assert login(client, "9001", TEST_PASSWORD).status_code == 403
    # ...and the already-issued token stops working.
    assert client.get("/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_admin_cannot_remove_own_admin_access(client, seed_users):
    uid = _user_id(client, "1000")
    assert (
        client.patch(f"/admin/users/{uid}", json={"role": "team_leader"}, headers=_auth(client, "1000")).status_code
        == 400
    )
    assert (
        client.patch(f"/admin/users/{uid}", json={"is_active": False}, headers=_auth(client, "1000")).status_code
        == 400
    )


def test_user_management_is_admin_only(client, seed_users):
    assert client.get("/admin/users", headers=_auth(client, "5260")).status_code == 403
    assert client.post("/admin/users", json={}, headers=_auth(client, "9001")).status_code == 403


def test_assign_lines_to_team_leader(client, seed_users, catalog):
    uid = _user_id(client, "5260")
    line_id = catalog["line_active_id"]
    r = client.put(
        f"/admin/users/{uid}/lines", json={"line_ids": [line_id]}, headers=_auth(client, "1000")
    )
    assert r.status_code == 200
    # Reflected in the admin user list.
    body = client.get("/admin/users", headers=_auth(client, "1000")).json()
    tl = next(u for u in body if u["personnel_id"] == "5260")
    assert [li["id"] for li in tl["lines"]] == [line_id]
