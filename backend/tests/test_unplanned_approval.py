"""Procurement approval gate for unplanned requests.

Unplanned requests (PN with no plan today) must be approved by procurement before
the warehouse can feed them: they start PENDING and locked, approval unlocks
feeding and starts the timer, rejection records a reason and keeps them locked.
"""

from fastapi.testclient import TestClient

from tests.conftest import access_token


def _auth(client: TestClient, personnel_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token(client, personnel_id)}"}


def _create_unplanned(client, catalog, material: str = "M1", qty: float = 1) -> dict:
    """POST an unplanned request (catalog PN has no plan today). Returns the JSON."""
    r = client.post(
        "/requests",
        json={
            "production_line_id": catalog["line_active_id"],
            "part_number_id": catalog["part_number_id"],
            "lines": [{"material_code": material, "quantity": qty}],
        },
        headers=_auth(client, "5260"),
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["is_planned"] is False
    return body


def test_unplanned_request_starts_pending(client, seed_users, catalog):
    body = _create_unplanned(client, catalog)
    assert body["unplanned_status"] == "PENDING"
    assert body["approved_at"] is None


def test_warehouse_cannot_feed_pending_unplanned(client, seed_users, catalog):
    """A PENDING unplanned line is not a feed target and can't be manually fed."""
    body = _create_unplanned(client, catalog, "M1", qty=5)
    line_id = body["lines"][0]["id"]

    # scan-by-HU finds no eligible open line (the pending line is excluded).
    scan = client.post(
        "/warehouse/scan", json={"hu": "HU-A01", "qty": 1}, headers=_auth(client, "9001")
    )
    assert scan.status_code == 404

    # the explicit manual-box / done paths spell out why it's locked.
    manual = client.post(
        f"/warehouse/request-lines/{line_id}/manual-box",
        json={"hu": "BOX-1", "qty": 1},
        headers=_auth(client, "9001"),
    )
    assert manual.status_code == 409
    assert "procurement" in manual.json()["detail"].lower()


def test_procurement_approve_unlocks_feeding(client, seed_users, catalog, make_user):
    make_user("7000", "procurement")
    body = _create_unplanned(client, catalog, "M1", qty=5)

    approved = client.patch(
        f"/unplanned-requests/{body['id']}/approve", headers=_auth(client, "7000")
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["unplanned_status"] == "APPROVED"
    assert approved.json()["approved_at"] is not None  # timer starts now

    # The warehouse can now feed it (catalog has M1 stock in HU-A01).
    scan = client.post(
        "/warehouse/scan", json={"hu": "HU-A01", "qty": 1}, headers=_auth(client, "9001")
    )
    assert scan.status_code == 200, scan.text


def test_procurement_reject_records_reason_and_keeps_locked(
    client, seed_users, catalog, make_user
):
    make_user("7000", "procurement")
    body = _create_unplanned(client, catalog, "M1", qty=5)
    line_id = body["lines"][0]["id"]

    rejected = client.patch(
        f"/unplanned-requests/{body['id']}/reject",
        json={"reason": "No stock"},
        headers=_auth(client, "7000"),
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["unplanned_status"] == "REJECTED"
    assert rejected.json()["rejected_reason"] == "No stock"

    manual = client.post(
        f"/warehouse/request-lines/{line_id}/manual-box",
        json={"hu": "BOX-1", "qty": 1},
        headers=_auth(client, "9001"),
    )
    assert manual.status_code == 409
    assert "rejected" in manual.json()["detail"].lower()


def test_reject_requires_a_known_reason(client, seed_users, catalog, make_user):
    make_user("7000", "procurement")
    body = _create_unplanned(client, catalog)
    bad = client.patch(
        f"/unplanned-requests/{body['id']}/reject",
        json={"reason": "Because I felt like it"},
        headers=_auth(client, "7000"),
    )
    assert bad.status_code == 422  # not one of the allowed reasons


def test_approve_forbidden_for_non_procurement(client, seed_users, catalog):
    body = _create_unplanned(client, catalog)
    # team leader and logistics may not approve.
    assert client.patch(
        f"/unplanned-requests/{body['id']}/approve", headers=_auth(client, "5260")
    ).status_code == 403
    assert client.patch(
        f"/unplanned-requests/{body['id']}/approve", headers=_auth(client, "9001")
    ).status_code == 403


def test_cannot_decide_an_already_decided_request(client, seed_users, catalog, make_user):
    make_user("7000", "procurement")
    body = _create_unplanned(client, catalog)
    assert client.patch(
        f"/unplanned-requests/{body['id']}/approve", headers=_auth(client, "7000")
    ).status_code == 200
    # Re-deciding a settled request is a conflict.
    again = client.patch(
        f"/unplanned-requests/{body['id']}/reject",
        json={"reason": "Other"},
        headers=_auth(client, "7000"),
    )
    assert again.status_code == 409


def test_planned_request_needs_no_approval(client, seed_users, catalog):
    """A planned request carries no unplanned_status and is feedable immediately.

    Seeded directly (the create path's weekly gate is date-sensitive and out of
    scope here) — the point is that the feeding guard lets a planned line through.
    """
    from datetime import UTC, datetime

    from app.models.requests import Request, RequestLine, RequestLineStatus
    from app.models.users import User
    from sqlalchemy import select

    from tests.conftest import _TestingSession

    db = _TestingSession()
    try:
        tl_id = db.scalar(select(User.id).where(User.personnel_id == "5260"))
        req = Request(
            production_line_id=catalog["line_active_id"],
            part_number_id=catalog["part_number_id"],
            requested_by=tl_id,
            created_at=datetime.now(UTC).replace(tzinfo=None),
            is_planned=True,  # unplanned_status left NULL
        )
        req.lines.append(
            RequestLine(material_code="M1", quantity=5, status=RequestLineStatus.SENT)
        )
        db.add(req)
        db.commit()
        assert req.unplanned_status is None
    finally:
        db.close()

    # Feedable straight away — no approval needed (catalog has M1 stock in HU-A01).
    scan = client.post(
        "/warehouse/scan", json={"hu": "HU-A01", "qty": 1}, headers=_auth(client, "9001")
    )
    assert scan.status_code == 200, scan.text