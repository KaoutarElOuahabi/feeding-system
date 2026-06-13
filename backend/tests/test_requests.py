"""Phase 5: request creation + production-side request endpoints.

Reuses the `catalog` fixture: part PN-1 has BOM materials M1 (qty 2) and M2 (qty 3).
"""

from datetime import UTC, date, datetime, timedelta

from app.core.dates import week_start
from app.models.master_data import DailyPlan
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.conftest import _TestingSession, access_token


def _auth(client: TestClient, personnel_id: str = "5260") -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token(client, personnel_id)}"}


def _add_daily_plan(
    line_id: int, material_code: str, qty: float = 100, plan_date: date | None = None
) -> None:
    """Line-level plan row (no part number) for the legacy line path."""
    db = _TestingSession()
    try:
        db.add(
            DailyPlan(
                plan_date=plan_date or datetime.now(UTC).date(),
                production_line_id=line_id,
                material_code=material_code,
                qty_needed_today=qty,
            )
        )
        db.commit()
    finally:
        db.close()


def _ensure_pn_plan(catalog, materials=("M1", "M2"), qty: float = 1000) -> None:
    """Per-PN plan rows so the catalog part number has weekly quantity to request."""
    db = _TestingSession()
    try:
        today = datetime.now(UTC).date()
        for mc in materials:
            exists = db.scalar(
                select(DailyPlan).where(
                    DailyPlan.plan_date == today,
                    DailyPlan.production_line_id == catalog["line_active_id"],
                    DailyPlan.part_number_id == catalog["part_number_id"],
                    DailyPlan.material_code == mc,
                )
            )
            if exists is None:
                db.add(
                    DailyPlan(
                        plan_date=today,
                        production_line_id=catalog["line_active_id"],
                        part_number_id=catalog["part_number_id"],
                        material_code=mc,
                        qty_needed_today=qty,
                    )
                )
        db.commit()
    finally:
        db.close()


def _create_request(client, catalog, lines=None, headers=None):
    if lines is None:
        lines = [{"material_code": "M1", "quantity": 5}]
    if headers is None:
        headers = _auth(client)  # pass headers={} explicitly to test the no-auth case
    _ensure_pn_plan(catalog)  # PN path is gated by weekly remaining
    body = {
        "production_line_id": catalog["line_active_id"],
        "part_number_id": catalog["part_number_id"],
        "lines": lines,
    }
    return client.post("/requests", json=body, headers=headers)


def _first_line_id(client, catalog) -> int:
    return _create_request(client, catalog).json()["lines"][0]["id"]


# --- POST /requests ---------------------------------------------------------
def test_create_request_requires_auth(client, seed_users, catalog):
    # Valid body, no token -> 401 (not 422).
    r = _create_request(client, catalog, headers={})
    assert r.status_code == 401


def test_create_request_forbidden_for_logistics(client, seed_users, catalog):
    r = _create_request(client, catalog, headers=_auth(client, "9001"))
    assert r.status_code == 403


def test_create_request_success(client, seed_users, catalog):
    r = _create_request(
        client,
        catalog,
        lines=[
            {"material_code": "M1", "quantity": 5},
            {"material_code": "M2", "quantity": 3},
        ],
    )
    assert r.status_code == 201
    body = r.json()
    assert body["part_number_id"] == catalog["part_number_id"]
    assert body["requested_by"] is not None
    assert len(body["lines"]) == 2
    assert {item["material_code"] for item in body["lines"]} == {"M1", "M2"}
    assert {item["status"] for item in body["lines"]} == {"SENT"}


def test_create_request_rejects_material_not_in_bom(client, seed_users, catalog):
    r = _create_request(client, catalog, lines=[{"material_code": "NOT-IN-BOM", "quantity": 1}])
    assert r.status_code == 400
    assert "BOM" in r.json()["detail"]


def test_create_request_without_part_number_uses_daily_plan(client, seed_users, catalog):
    """The production flow omits part_number_id; materials are validated against
    today's plan for the line instead of a BOM."""
    line_id = catalog["line_active_id"]
    _add_daily_plan(line_id, "M1", qty=100)

    body = {"production_line_id": line_id, "lines": [{"material_code": "M1", "quantity": 7}]}
    r = client.post("/requests", json=body, headers=_auth(client))
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["part_number_id"] is None
    assert data["lines"][0]["material_code"] == "M1"
    assert data["lines"][0]["status"] == "SENT"


def test_create_request_without_pn_rejects_unplanned_material(client, seed_users, catalog):
    line_id = catalog["line_active_id"]
    _add_daily_plan(line_id, "M1", qty=100)  # only M1 is planned this week

    # M2 has no weekly plan -> no remaining quantity -> blocked.
    body = {"production_line_id": line_id, "lines": [{"material_code": "M2", "quantity": 1}]}
    r = client.post("/requests", json=body, headers=_auth(client))
    assert r.status_code == 400
    assert "Weekly quantity reached" in r.json()["detail"]


def test_create_request_allows_exceeding_todays_plan(client, seed_users, catalog):
    """A request may exceed today's plan as long as it stays within the week's total."""
    line_id = catalog["line_active_id"]
    today = datetime.now(UTC).date()
    ws = week_start(today)
    other_day = ws if today != ws else ws + timedelta(days=1)
    _add_daily_plan(line_id, "M1", qty=10)  # today's plan = 10
    _add_daily_plan(line_id, "M1", qty=40, plan_date=other_day)  # weekly total = 50

    # 50 exceeds today's plan of 10 but is within the week's total of 50 -> allowed.
    body = {"production_line_id": line_id, "lines": [{"material_code": "M1", "quantity": 50}]}
    r = client.post("/requests", json=body, headers=_auth(client))
    assert r.status_code == 201, r.text
    assert r.json()["lines"][0]["quantity"] == 50.0


def test_create_request_blocks_when_quantity_exceeds_weekly(client, seed_users, catalog):
    """A quantity larger than the weekly remaining is rejected (server-side guard).

    Guards the team-leader screen that no longer shows weekly numbers: the system
    still enforces them, so an impossible quantity can't be sent.
    """
    line_id = catalog["line_active_id"]
    _add_daily_plan(line_id, "M1", qty=10)  # weekly total 10, nothing used yet

    body = {"production_line_id": line_id, "lines": [{"material_code": "M1", "quantity": 50}]}
    r = client.post("/requests", json=body, headers=_auth(client))
    assert r.status_code == 400
    assert "exceeds what's available this week" in r.json()["detail"]


def test_create_request_blocks_when_weekly_reached(client, seed_users, catalog):
    """Once the week is fully used, further requests are blocked."""
    line_id = catalog["line_active_id"]
    _add_daily_plan(line_id, "M1", qty=100)

    # First request consumes the whole week.
    first = client.post(
        "/requests",
        json={"production_line_id": line_id, "lines": [{"material_code": "M1", "quantity": 100}]},
        headers=_auth(client),
    )
    assert first.status_code == 201, first.text

    # Now remaining = 0 -> blocked, regardless of how little is requested.
    second = client.post(
        "/requests",
        json={"production_line_id": line_id, "lines": [{"material_code": "M1", "quantity": 1}]},
        headers=_auth(client),
    )
    assert second.status_code == 400
    assert "Weekly quantity reached" in second.json()["detail"]


def test_create_request_pn_blocks_when_weekly_zero(client, seed_users, catalog):
    """A BOM material with no plan this week has 0 weekly remaining -> blocked."""
    # No _ensure_pn_plan: M1 is in the BOM but not planned this week.
    body = {
        "production_line_id": catalog["line_active_id"],
        "part_number_id": catalog["part_number_id"],
        "lines": [{"material_code": "M1", "quantity": 1}],
    }
    r = client.post("/requests", json=body, headers=_auth(client))
    assert r.status_code == 400
    assert "Weekly quantity reached" in r.json()["detail"]


def test_create_request_pn_resend_creates_separate_request(client, seed_users, catalog):
    """Re-sending the same PN the same day is allowed and creates a NEW, separate
    request (not added to the first). The soft warning lives on the client."""
    _ensure_pn_plan(catalog)
    body = {
        "production_line_id": catalog["line_active_id"],
        "part_number_id": catalog["part_number_id"],
        "lines": [{"material_code": "M1", "quantity": 5}],
    }
    first = client.post("/requests", json=body, headers=_auth(client))
    assert first.status_code == 201, first.text

    second = client.post("/requests", json=body, headers=_auth(client))
    assert second.status_code == 201, second.text
    # Two distinct requests, both heading to the warehouse queue.
    assert second.json()["id"] != first.json()["id"]


def test_create_request_pn_resend_allowed_after_cancel(client, seed_users, catalog):
    """Cancelling the open request frees the PN to be sent again."""
    _ensure_pn_plan(catalog)
    body = {
        "production_line_id": catalog["line_active_id"],
        "part_number_id": catalog["part_number_id"],
        "lines": [{"material_code": "M1", "quantity": 5}],
    }
    first = client.post("/requests", json=body, headers=_auth(client))
    line_id = first.json()["lines"][0]["id"]
    client.patch(f"/request-lines/{line_id}/cancel", headers=_auth(client))

    again = client.post("/requests", json=body, headers=_auth(client))
    assert again.status_code == 201, again.text


def test_create_request_rejects_nonpositive_quantity(client, seed_users, catalog):
    r = _create_request(client, catalog, lines=[{"material_code": "M1", "quantity": 0}])
    assert r.status_code == 422  # schema validation (gt=0)


def test_create_request_rejects_empty_lines(client, seed_users, catalog):
    r = _create_request(client, catalog, lines=[])
    assert r.status_code == 422


# --- GET /requests/mine -----------------------------------------------------
def test_list_mine_requires_auth(client):
    assert client.get("/requests/mine").status_code == 401


def test_list_mine_returns_only_my_requests(client, seed_users, catalog):
    _create_request(client, catalog)
    r = client.get("/requests/mine", headers=_auth(client))
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 1
    assert len(data[0]["lines"]) == 1


def test_list_mine_status_filter(client, seed_users, catalog):
    _create_request(client, catalog)  # one SENT line
    sent = client.get("/requests/mine?status=SENT", headers=_auth(client)).json()
    assert len(sent) == 1
    done = client.get("/requests/mine?status=DONE", headers=_auth(client)).json()
    assert done == []


# --- PATCH cancel -----------------------------------------------------------
def test_cancel_sets_cancelled_when_sent(client, seed_users, catalog):
    line_id = _first_line_id(client, catalog)
    r = client.patch(f"/request-lines/{line_id}/cancel", headers=_auth(client))
    assert r.status_code == 200
    assert r.json()["status"] == "CANCELLED"


def test_cancel_rejected_when_not_sent(client, seed_users, catalog):
    line_id = _first_line_id(client, catalog)
    client.patch(f"/request-lines/{line_id}/cancel", headers=_auth(client))  # -> CANCELLED
    r = client.patch(f"/request-lines/{line_id}/cancel", headers=_auth(client))
    assert r.status_code == 409


def test_cannot_cancel_once_feeding_started(client, seed_users, catalog):
    """A line can be cancelled only while SENT; once the warehouse scans a box into
    it (IN_PROGRESS), cancelling is rejected."""
    line_id = _first_line_id(client, catalog)  # M1 line, SENT
    scan = client.post("/warehouse/scan", json={"hu": "HU-A01"}, headers=_auth(client, "9001"))
    assert scan.status_code == 200, scan.text
    r = client.patch(f"/request-lines/{line_id}/cancel", headers=_auth(client))
    assert r.status_code == 409


# --- PATCH receive ----------------------------------------------------------
def test_receive_stamps_received_at_without_changing_status(client, seed_users, catalog):
    """Receipt is an optional team-leader ack: it stamps received_at but leaves the
    warehouse-owned lifecycle (status) untouched."""
    line_id = _first_line_id(client, catalog)
    r = client.patch(f"/request-lines/{line_id}/receive", headers=_auth(client))
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "SENT"
    assert body["received_at"] is not None


def test_receive_rejected_when_cancelled(client, seed_users, catalog):
    """A cancelled line cannot be acknowledged."""
    line_id = _first_line_id(client, catalog)
    client.patch(f"/request-lines/{line_id}/cancel", headers=_auth(client))  # -> CANCELLED
    r = client.patch(f"/request-lines/{line_id}/receive", headers=_auth(client))
    assert r.status_code == 409


# --- auth / role / ownership on PATCH ---------------------------------------
def test_patch_requires_auth(client, seed_users, catalog):
    line_id = _first_line_id(client, catalog)
    assert client.patch(f"/request-lines/{line_id}/cancel").status_code == 401


def test_patch_forbidden_for_logistics(client, seed_users, catalog):
    line_id = _first_line_id(client, catalog)
    r = client.patch(f"/request-lines/{line_id}/cancel", headers=_auth(client, "9001"))
    assert r.status_code == 403


def test_cannot_modify_another_users_line(client, seed_users, catalog, make_user):
    line_id = _first_line_id(client, catalog)  # owned by 5260
    make_user("5261", "team_leader")
    r = client.patch(f"/request-lines/{line_id}/cancel", headers=_auth(client, "5261"))
    assert r.status_code == 403


def test_patch_missing_line_returns_404(client, seed_users):
    r = client.patch("/request-lines/999999/cancel", headers=_auth(client))
    assert r.status_code == 404
