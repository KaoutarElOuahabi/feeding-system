"""Unplanned requests require procurement approval before warehouse sees them (Plan B gating).

V2 gating: an unplanned request (PN with no plan today) is created with
unplanned_status="PENDING", hidden from the warehouse queue, and only becomes
feedable after procurement approves it (unplanned_status="APPROVED").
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


def test_unplanned_request_is_gated_pending(client, seed_users, catalog):
    """Unplanned requests are created with unplanned_status="PENDING"."""
    body = _create_unplanned(client, catalog)
    # Plan B gating: unplanned_status is set to PENDING (awaiting procurement approval).
    assert body["unplanned_status"] == "PENDING"


def test_warehouse_cannot_feed_unplanned_until_approved(client, seed_users, catalog):
    """An unplanned line is NOT feedable until procurement approves it."""
    _create_unplanned(client, catalog, "M1", qty=5)

    # Try to scan for the unplanned line — should not match (not in queue).
    queue = client.get(
        "/warehouse/queue?planned=false", headers=_auth(client, "9001")
    ).json()
    assert len(queue) == 0  # Hidden until approved


def test_unplanned_request_approved_appears_in_queue(client, seed_users, catalog):
    """After procurement approves, the unplanned request appears in warehouse queue."""
    body = _create_unplanned(client, catalog, "M1", qty=1)
    request_id = body["id"]
    line_id = body["lines"][0]["id"]

    # Procurement approves the request
    approve_response = client.post(
        f"/warehouse/requests/{request_id}/approve",
        headers=_auth(client, "1000"),  # admin
    )
    assert approve_response.status_code == 200

    # Now the line appears in warehouse queue
    queue = client.get(
        "/warehouse/queue?planned=false", headers=_auth(client, "9001")
    ).json()
    ids = {i["request_line_id"] for i in queue}
    assert line_id in ids


def test_unplanned_request_after_approval_is_feedable(client, seed_users, catalog):
    """After approval, warehouse can feed the unplanned line."""
    body = _create_unplanned(client, catalog, "M1", qty=5)
    request_id = body["id"]

    # Procurement approves it
    client.post(
        f"/warehouse/requests/{request_id}/approve",
        headers=_auth(client, "1000"),
    )

    # Now warehouse can scan (catalog has M1 stock in HU-A01).
    scan = client.post(
        "/warehouse/scan", json={"hu": "HU-A01", "qty": 1}, headers=_auth(client, "9001")
    )
    assert scan.status_code == 200


def test_unplanned_approval_can_override_line_quantities(client, seed_users, catalog):
    body = _create_unplanned(client, catalog, "M1", qty=5)
    request_id = body["id"]
    line_id = body["lines"][0]["id"]

    approve_response = client.post(
        f"/warehouse/requests/{request_id}/approve",
        json={"lines": [{"request_line_id": line_id, "quantity": 2.5}]},
        headers=_auth(client, "1000"),
    )
    assert approve_response.status_code == 200, approve_response.text

    mine = client.get("/requests/mine", headers=_auth(client, "5260"))
    assert mine.status_code == 200, mine.text
    req = next(r for r in mine.json() if r["id"] == request_id)
    assert float(req["lines"][0]["quantity"]) == 2.5


def test_unplanned_line_supports_manual_box_and_done_after_approval(client, seed_users, catalog):
    """After approval, procurement can add manual box and warehouse can mark done."""
    body = _create_unplanned(client, catalog, "M1", qty=5)
    request_id = body["id"]
    line_id = body["lines"][0]["id"]

    # Procurement approves it
    client.post(
        f"/warehouse/requests/{request_id}/approve",
        headers=_auth(client, "1000"),
    )

    # Manual box works
    manual = client.post(
        f"/warehouse/request-lines/{line_id}/manual-box",
        json={"hu": "BOX-1", "batch": "MAN-B-UNP", "qty": 1},
        headers=_auth(client, "1000"),
    )
    assert manual.status_code == 200, manual.text

    # Mark done works
    done = client.patch(
        f"/warehouse/request-lines/{line_id}/done", headers=_auth(client, "9001")
    )
    assert done.status_code == 200, done.text
