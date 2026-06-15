"""Unplanned requests go straight to the warehouse (no procurement approval).

V1 simplification: an unplanned request (PN with no plan today) is born immediately
feedable and lands on the warehouse Unplanned queue — there is no PENDING / approve /
reject flow anymore.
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


def test_unplanned_request_is_not_gated(client, seed_users, catalog):
    body = _create_unplanned(client, catalog)
    # No procurement gate: unplanned_status stays null.
    assert body["unplanned_status"] is None


def test_warehouse_can_feed_unplanned_immediately(client, seed_users, catalog):
    """An unplanned line is feedable right away — no approval step."""
    _create_unplanned(client, catalog, "M1", qty=5)

    # scan-by-HU feeds the unplanned line (catalog has M1 stock in HU-A01).
    scan = client.post(
        "/warehouse/scan", json={"hu": "HU-A01", "qty": 1}, headers=_auth(client, "9001")
    )
    assert scan.status_code == 200, scan.text


def test_unplanned_line_supports_manual_box_and_done(client, seed_users, catalog):
    body = _create_unplanned(client, catalog, "M1", qty=5)
    line_id = body["lines"][0]["id"]

    manual = client.post(
        f"/warehouse/request-lines/{line_id}/manual-box",
        json={"hu": "BOX-1", "qty": 1},
        headers=_auth(client, "9001"),
    )
    assert manual.status_code == 200, manual.text

    done = client.patch(
        f"/warehouse/request-lines/{line_id}/done", headers=_auth(client, "9001")
    )
    assert done.status_code == 200, done.text


def test_unplanned_shows_on_unplanned_queue(client, seed_users, catalog):
    line_id = _create_unplanned(client, catalog, "M1", qty=1)["lines"][0]["id"]
    queue = client.get(
        "/warehouse/queue?planned=false", headers=_auth(client, "9001")
    ).json()
    ids = {i["request_line_id"] for i in queue}
    assert line_id in ids
    assert all(i["is_planned"] is False for i in queue)
