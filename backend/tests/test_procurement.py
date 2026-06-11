"""Stage C — the procurement loop (request more → accept → approve/reject)."""

from datetime import UTC, datetime

from app.core.dates import week_start
from app.models.master_data import WeeklyAdjustment
from fastapi.testclient import TestClient

from tests.conftest import _TestingSession, access_token


def _auth(client: TestClient, personnel_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token(client, personnel_id)}"}


def _create(client: TestClient, catalog, qty: float = 50) -> int:
    """Team leader raises a procurement request for PN-1 / M1; returns its id."""
    r = client.post(
        "/procurement-requests",
        json={
            "production_line_id": catalog["line_active_id"],
            "part_number_id": catalog["part_number_id"],
            "material_code": "M1",
            "qty_requested": qty,
            "requester_comment": "Need more for an extra run",
        },
        headers=_auth(client, "5260"),
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_team_leader_creates_procurement_request(client, seed_users, catalog):
    req_id = _create(client, catalog)
    body = client.get("/procurement-requests/mine", headers=_auth(client, "5260")).json()
    assert [r["id"] for r in body] == [req_id]
    assert body[0]["status"] == "PENDING"
    assert body[0]["accepted_by"] is None


def test_only_team_leader_can_create(client, seed_users, catalog, make_user):
    make_user("7000", "procurement")
    r = client.post(
        "/procurement-requests",
        json={
            "production_line_id": catalog["line_active_id"],
            "part_number_id": catalog["part_number_id"],
            "material_code": "M1",
            "qty_requested": 10,
        },
        headers=_auth(client, "7000"),
    )
    assert r.status_code == 403


def test_accept_then_approve_adds_weekly_remaining(client, seed_users, catalog, make_user):
    make_user("7000", "procurement")
    req_id = _create(client, catalog, qty=50)

    # Procurement claims it.
    r = client.post(f"/procurement-requests/{req_id}/accept", headers=_auth(client, "7000"))
    assert r.status_code == 200
    assert r.json()["accepted_by_name"] == "User 7000"

    # Approve 40 -> a +40 weekly adjustment for (this week, PN-1, M1).
    r = client.post(
        f"/procurement-requests/{req_id}/approve",
        json={"qty_approved": 40, "procurement_comment": "Approved partial"},
        headers=_auth(client, "7000"),
    )
    assert r.status_code == 200
    assert r.json()["status"] == "APPROVED"
    assert r.json()["qty_approved"] == 40.0

    db = _TestingSession()
    try:
        adj = (
            db.query(WeeklyAdjustment)
            .filter(
                WeeklyAdjustment.week_start == week_start(datetime.now(UTC).date()),
                WeeklyAdjustment.part_number_id == catalog["part_number_id"],
                WeeklyAdjustment.material_code == "M1",
            )
            .one()
        )
        assert float(adj.manual_adjustment) == 40.0
    finally:
        db.close()


def test_first_to_accept_wins(client, seed_users, catalog, make_user):
    make_user("7000", "procurement")
    make_user("7001", "procurement")
    req_id = _create(client, catalog)

    first = client.post(f"/procurement-requests/{req_id}/accept", headers=_auth(client, "7000"))
    assert first.status_code == 200
    second = client.post(f"/procurement-requests/{req_id}/accept", headers=_auth(client, "7001"))
    assert second.status_code == 409


def test_only_claimer_can_approve(client, seed_users, catalog, make_user):
    make_user("7000", "procurement")
    make_user("7001", "procurement")
    req_id = _create(client, catalog)

    client.post(f"/procurement-requests/{req_id}/accept", headers=_auth(client, "7000"))
    # A different procurement user cannot decide it.
    r = client.post(
        f"/procurement-requests/{req_id}/approve",
        json={"qty_approved": 10},
        headers=_auth(client, "7001"),
    )
    assert r.status_code == 403


def test_reject_requires_reason_and_sets_status(client, seed_users, catalog, make_user):
    make_user("7000", "procurement")
    req_id = _create(client, catalog)
    client.post(f"/procurement-requests/{req_id}/accept", headers=_auth(client, "7000"))

    # Empty reason is rejected by validation.
    bad = client.post(
        f"/procurement-requests/{req_id}/reject",
        json={"procurement_comment": ""},
        headers=_auth(client, "7000"),
    )
    assert bad.status_code == 422

    ok = client.post(
        f"/procurement-requests/{req_id}/reject",
        json={"procurement_comment": "Supplier lead time too long"},
        headers=_auth(client, "7000"),
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "REJECTED"
    assert ok.json()["procurement_comment"] == "Supplier lead time too long"

    # No weekly adjustment was created by a rejection.
    db = _TestingSession()
    try:
        assert db.query(WeeklyAdjustment).count() == 0
    finally:
        db.close()


def test_admin_can_approve_without_explicit_accept(client, seed_users, catalog):
    req_id = _create(client, catalog)
    r = client.post(
        f"/procurement-requests/{req_id}/approve",
        json={"qty_approved": 25},
        headers=_auth(client, "1000"),  # admin
    )
    assert r.status_code == 200
    assert r.json()["status"] == "APPROVED"


def test_queue_requires_procurement_or_admin(client, seed_users, catalog, make_user):
    make_user("7000", "procurement")
    _create(client, catalog)
    assert client.get("/procurement-requests", headers=_auth(client, "5260")).status_code == 403
    assert client.get("/procurement-requests", headers=_auth(client, "7000")).status_code == 200
    assert client.get("/procurement-requests", headers=_auth(client, "1000")).status_code == 200
