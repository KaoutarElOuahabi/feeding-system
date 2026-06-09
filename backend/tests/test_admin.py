"""Stage A admin endpoints: line assignment and weekly freeze/release."""

from datetime import UTC, datetime

from app.models.master_data import DailyPlan
from fastapi.testclient import TestClient

from tests.conftest import _TestingSession, access_token


def _auth(client: TestClient, personnel_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token(client, personnel_id)}"}


def _user_id(client, personnel_id: str) -> int:
    # /me returns the current user's id.
    return client.get("/me", headers=_auth(client, personnel_id)).json()["id"]


# --- line assignment --------------------------------------------------------
def test_admin_assigns_lines_and_team_leader_sees_them(client, seed_users, catalog):
    tl_id = _user_id(client, "5260")
    line_id = catalog["line_active_id"]

    # Team leader sees nothing before assignment.
    assert client.get("/production-lines", headers=_auth(client, "5260")).json() == []

    # Admin assigns the line.
    r = client.put(
        f"/admin/users/{tl_id}/lines",
        json={"line_ids": [line_id]},
        headers=_auth(client, "1000"),
    )
    assert r.status_code == 200
    assert [li["id"] for li in r.json()] == [line_id]

    # Now the team leader sees it.
    seen = client.get("/production-lines", headers=_auth(client, "5260")).json()
    assert [li["id"] for li in seen] == [line_id]


def test_admin_line_assignment_requires_admin(client, seed_users, catalog):
    tl_id = _user_id(client, "5260")
    r = client.put(
        f"/admin/users/{tl_id}/lines",
        json={"line_ids": [catalog["line_active_id"]]},
        headers=_auth(client, "5260"),  # team leader, not admin
    )
    assert r.status_code == 403


# --- weekly freeze/release --------------------------------------------------
def test_admin_freeze_forces_weekly_remaining_to_zero(client, seed_users, catalog):
    line_id = catalog["line_active_id"]
    pn = catalog["part_number_id"]

    db = _TestingSession()
    try:
        db.add(
            DailyPlan(
                plan_date=datetime.now(UTC).date(),
                production_line_id=line_id,
                part_number_id=pn,
                material_code="M1",
                qty_needed_today=100,
            )
        )
        db.commit()
    finally:
        db.close()

    r = client.post(
        "/admin/weekly-adjustment",
        json={"part_number_id": pn, "material_code": "M1", "frozen": True},
        headers=_auth(client, "1000"),
    )
    assert r.status_code == 200
    assert r.json()["qty_weekly_remaining"] == 0.0


def test_admin_release_adds_weekly_quantity(client, seed_users, catalog):
    pn = catalog["part_number_id"]
    # M1 not planned this week -> base remaining 0; a +50 release makes it requestable.
    r = client.post(
        "/admin/weekly-adjustment",
        json={"part_number_id": pn, "material_code": "M1", "manual_adjustment": 50},
        headers=_auth(client, "1000"),
    )
    assert r.status_code == 200
    assert r.json()["qty_weekly_remaining"] == 50.0
