"""Phase 4 read endpoints: production-lines, part-numbers, materials.

Phase 11 adds /daily-plan/today.
"""

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.models.master_data import DailyPlan
from app.models.requests import Request, RequestLine, RequestLineStatus
from app.models.users import User
from tests.conftest import TEST_PASSWORD, _TestingSession, access_token
from app.core.security import hash_password


def _auth(client: TestClient, personnel_id: str = "5260") -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token(client, personnel_id)}"}


# --- /production-lines -------------------------------------------------------
def test_production_lines_requires_auth(client):
    assert client.get("/production-lines").status_code == 401


def test_production_lines_lists_only_active(client, seed_users, catalog):
    r = client.get("/production-lines", headers=_auth(client))
    assert r.status_code == 200
    data = r.json()
    names = [item["name"] for item in data]
    assert "Line A" in names
    assert "Line Z" not in names  # inactive excluded
    assert all(item["is_active"] for item in data)


# --- /part-numbers ----------------------------------------------------------
def test_part_numbers_requires_auth(client):
    assert client.get("/part-numbers?line_id=1").status_code == 401


def test_part_numbers_requires_line_id(client, seed_users):
    r = client.get("/part-numbers", headers=_auth(client))
    assert r.status_code == 422  # missing required query param


def test_part_numbers_filtered_by_line(client, seed_users, catalog):
    r = client.get(
        f"/part-numbers?line_id={catalog['line_active_id']}", headers=_auth(client)
    )
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 1
    assert data[0]["part_number"] == "PN-1"
    assert data[0]["production_line_id"] == catalog["line_active_id"]


def test_part_numbers_empty_for_line_without_parts(client, seed_users, catalog):
    r = client.get(
        f"/part-numbers?line_id={catalog['line_inactive_id']}", headers=_auth(client)
    )
    assert r.status_code == 200
    assert r.json() == []


# --- /materials -------------------------------------------------------------
def test_materials_requires_auth(client):
    assert client.get("/materials?part_number_id=1").status_code == 401


def test_materials_returns_bom_with_aggregated_stock(client, seed_users, catalog):
    r = client.get(
        f"/materials?part_number_id={catalog['part_number_id']}", headers=_auth(client)
    )
    assert r.status_code == 200
    by_code = {m["material_code"]: m for m in r.json()}

    assert set(by_code) == {"M1", "M2"}
    # M1: two stock rows summed (10 + 5)
    assert by_code["M1"]["qty_in_stock"] == 15.0
    assert by_code["M1"]["qty_per_unit"] == 2.0
    assert by_code["M1"]["description"] == "Material one"
    assert by_code["M1"]["stock_last_updated"] is not None
    # M2: no stock rows -> 0 and no timestamp
    assert by_code["M2"]["qty_in_stock"] == 0.0
    assert by_code["M2"]["qty_per_unit"] == 3.0
    assert by_code["M2"]["stock_last_updated"] is None


# --- /daily-plan/today ------------------------------------------------------
def test_daily_plan_requires_auth(client):
    assert client.get("/daily-plan/today?line_id=1").status_code == 401


def test_daily_plan_requires_line_id(client, seed_users):
    r = client.get("/daily-plan/today", headers=_auth(client))
    assert r.status_code == 422  # missing required query param


def test_daily_plan_today_computes_remaining(client, seed_users, catalog):
    """needed - (today's non-cancelled requests) = remaining (floored at 0)."""
    line_id = catalog["line_active_id"]
    part_id = catalog["part_number_id"]

    db = _TestingSession()
    try:
        today = datetime.now(UTC).date()
        # Plan: M1 needs 100, M2 needs 50.
        db.add_all(
            [
                DailyPlan(
                    plan_date=today,
                    production_line_id=line_id,
                    material_code="M1",
                    qty_needed_today=100,
                ),
                DailyPlan(
                    plan_date=today,
                    production_line_id=line_id,
                    material_code="M2",
                    qty_needed_today=50,
                ),
            ]
        )
        requester = User(
            personnel_id="7777",
            full_name="Requester",
            role="team_leader",
            password_hash=hash_password(TEST_PASSWORD),
        )
        db.add(requester)
        db.flush()

        # Today's request on this line: 30 of M1 (SENT, counts) and a CANCELLED
        # 40 of M1 (must NOT count). M2 has no requests today.
        request = Request(
            production_line_id=line_id,
            part_number_id=part_id,
            requested_by=requester.id,
        )
        request.lines.append(
            RequestLine(material_code="M1", quantity=30, status=RequestLineStatus.SENT)
        )
        request.lines.append(
            RequestLine(
                material_code="M1", quantity=40, status=RequestLineStatus.CANCELLED
            )
        )
        db.add(request)
        db.commit()
    finally:
        db.close()

    r = client.get(f"/daily-plan/today?line_id={line_id}", headers=_auth(client))
    assert r.status_code == 200
    by_code = {item["material_code"]: item for item in r.json()}

    assert set(by_code) == {"M1", "M2"}
    # M1: 30 requested (cancelled 40 excluded), 100 - 30 = 70 remaining.
    assert by_code["M1"]["qty_needed_today"] == 100.0
    assert by_code["M1"]["qty_requested_today"] == 30.0
    assert by_code["M1"]["qty_remaining"] == 70.0
    # Material metadata + stock travel with the plan row (no separate lookup).
    assert by_code["M1"]["description"] == "Material one"
    assert by_code["M1"]["qty_in_stock"] == 15.0  # 10 + 5 from catalog
    assert "uom" in by_code["M1"]
    # M2: nothing requested today, no stock.
    assert by_code["M2"]["qty_requested_today"] == 0.0
    assert by_code["M2"]["qty_remaining"] == 50.0
    assert by_code["M2"]["qty_in_stock"] == 0.0


def test_daily_plan_remaining_never_negative(client, seed_users, catalog):
    line_id = catalog["line_active_id"]
    part_id = catalog["part_number_id"]

    db = _TestingSession()
    try:
        today = datetime.now(UTC).date()
        db.add(
            DailyPlan(
                plan_date=today,
                production_line_id=line_id,
                material_code="M1",
                qty_needed_today=10,
            )
        )
        requester = User(
            personnel_id="7778",
            full_name="Requester2",
            role="team_leader",
            password_hash=hash_password(TEST_PASSWORD),
        )
        db.add(requester)
        db.flush()
        request = Request(production_line_id=line_id, part_number_id=part_id, requested_by=requester.id)
        # Requested 25 against a plan of 10 -> remaining floored at 0.
        request.lines.append(
            RequestLine(material_code="M1", quantity=25, status=RequestLineStatus.SENT)
        )
        db.add(request)
        db.commit()
    finally:
        db.close()

    r = client.get(f"/daily-plan/today?line_id={line_id}", headers=_auth(client))
    assert r.status_code == 200
    item = r.json()[0]
    assert item["qty_requested_today"] == 25.0
    assert item["qty_remaining"] == 0.0
