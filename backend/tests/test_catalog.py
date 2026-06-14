"""Phase 4 read endpoints: production-lines, part-numbers, materials.

Phase 11 adds /daily-plan/today.
"""

from datetime import UTC, datetime, timedelta

from app.core.dates import plan_week_range
from app.core.security import hash_password
from app.models.master_data import DailyPlan
from app.models.requests import Request, RequestLine, RequestLineStatus
from app.models.users import User, UserLine
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.conftest import (
    TEST_PASSWORD,
    _TestingSession,
    access_token,
    plan_seed_dates,
)


def _auth(client: TestClient, personnel_id: str = "5260") -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token(client, personnel_id)}"}


def _assign_lines(personnel_id: str, line_ids: list[int]) -> None:
    db = _TestingSession()
    try:
        uid = db.scalar(select(User.id).where(User.personnel_id == personnel_id))
        for line_id in line_ids:
            db.add(UserLine(user_id=uid, line_id=line_id))
        db.commit()
    finally:
        db.close()


# --- /production-lines -------------------------------------------------------
def test_production_lines_requires_auth(client):
    assert client.get("/production-lines").status_code == 401


def test_production_lines_lists_only_active(client, seed_users, catalog):
    # Team leaders see only assigned lines; assign both, inactive is still excluded.
    _assign_lines("5260", [catalog["line_active_id"], catalog["line_inactive_id"]])
    r = client.get("/production-lines", headers=_auth(client))
    assert r.status_code == 200
    data = r.json()
    names = [item["name"] for item in data]
    assert "Line A" in names
    assert "Line Z" not in names  # inactive excluded even though assigned
    assert all(item["is_active"] for item in data)


def test_production_lines_empty_when_team_leader_unassigned(client, seed_users, catalog):
    r = client.get("/production-lines", headers=_auth(client))  # 5260, no assignment
    assert r.status_code == 200
    assert r.json() == []


def test_production_lines_admin_sees_all_active(client, seed_users, catalog):
    r = client.get("/production-lines", headers=_auth(client, "1000"))  # admin
    assert r.status_code == 200
    names = [item["name"] for item in r.json()]
    assert "Line A" in names  # admin is not scoped to assignments
    assert "Line Z" not in names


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


def test_daily_plan_today_computes_weekly_remaining(client, seed_users, catalog):
    """weekly_total - (this week's non-cancelled requests) = weekly_remaining (floored at 0)."""
    line_id = catalog["line_active_id"]
    part_id = catalog["part_number_id"]

    db = _TestingSession()
    try:
        # Plan: M1 needs 100, M2 needs 50. Seed today (for qty_planned_today) plus an
        # in-window day (for qty_weekly_total) so figures hold on Sundays too. The
        # Sunday-only row never inflates the weekly total (Sunday is outside Mon–Sat).
        db.add_all(
            [
                DailyPlan(
                    plan_date=plan_date,
                    production_line_id=line_id,
                    material_code=code,
                    qty_needed_today=qty,
                )
                for code, qty in (("M1", 100), ("M2", 50))
                for plan_date in plan_seed_dates()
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
    # M1: only today planned -> weekly_total == today's plan. 30 requested this
    # week (cancelled 40 excluded), 100 - 30 = 70 remaining.
    assert by_code["M1"]["qty_planned_today"] == 100.0
    assert by_code["M1"]["qty_weekly_total"] == 100.0
    assert by_code["M1"]["qty_weekly_used"] == 30.0
    assert by_code["M1"]["qty_weekly_remaining"] == 70.0
    # Material metadata + stock travel with the plan row (no separate lookup).
    assert by_code["M1"]["description"] == "Material one"
    assert by_code["M1"]["qty_in_stock"] == 15.0  # 10 + 5 from catalog
    assert "uom" in by_code["M1"]
    # M2: nothing requested this week, no stock.
    assert by_code["M2"]["qty_weekly_used"] == 0.0
    assert by_code["M2"]["qty_weekly_remaining"] == 50.0
    assert by_code["M2"]["qty_in_stock"] == 0.0


def test_daily_plan_weekly_total_sums_planned_days(client, seed_users, catalog):
    """qty_weekly_total sums every planned day Mon–Sat; qty_planned_today is just today's row."""
    line_id = catalog["line_active_id"]

    db = _TestingSession()
    try:
        today = datetime.now(UTC).date()
        plan_start, plan_end = plan_week_range(today)
        # An in-week day (always Mon–Sat) that is distinct from today.
        other_day = plan_start if plan_start != today else plan_start + timedelta(days=1)
        db.add_all(
            [
                DailyPlan(
                    plan_date=today,
                    production_line_id=line_id,
                    material_code="M1",
                    qty_needed_today=100,
                ),
                DailyPlan(
                    plan_date=other_day,
                    production_line_id=line_id,
                    material_code="M1",
                    qty_needed_today=250,
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    r = client.get(f"/daily-plan/today?line_id={line_id}", headers=_auth(client))
    assert r.status_code == 200
    item = next(i for i in r.json() if i["material_code"] == "M1")
    assert item["qty_planned_today"] == 100.0
    # other_day is always in-week; today counts only when it's a Mon–Sat planned day.
    expected_total = 250.0 + (100.0 if plan_start <= today < plan_end else 0.0)
    assert item["qty_weekly_total"] == expected_total
    assert item["qty_weekly_remaining"] == expected_total


def test_daily_plan_weekly_remaining_never_negative(client, seed_users, catalog):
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
        request = Request(
            production_line_id=line_id, part_number_id=part_id, requested_by=requester.id
        )
        # Requested 25 against a weekly total of 10 -> remaining floored at 0.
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
    assert item["qty_weekly_used"] == 25.0
    assert item["qty_weekly_remaining"] == 0.0


# --- /part-numbers/{id}/materials (Stage A: PN plan, no stock) ----------------
def test_part_number_materials_weekly_no_stock(client, seed_users, catalog):
    line_id = catalog["line_active_id"]
    pn = catalog["part_number_id"]
    _assign_lines("5260", [line_id])

    db = _TestingSession()
    try:
        # Seed today (for qty_planned_today) plus an in-window day (for qty_weekly_total)
        # so the figures hold on Sundays too. The Sunday-only row never inflates the
        # weekly total — Sunday is outside the Mon–Sat plan window.
        db.add_all(
            [
                DailyPlan(
                    plan_date=plan_date,
                    production_line_id=line_id,
                    part_number_id=pn,
                    material_code="M1",
                    qty_needed_today=100,
                )
                for plan_date in plan_seed_dates()
            ]
        )
        db.commit()
    finally:
        db.close()

    r = client.get(f"/part-numbers/{pn}/materials", headers=_auth(client))
    assert r.status_code == 200
    items = {i["material_code"]: i for i in r.json()}
    assert "M1" in items
    m1 = items["M1"]
    assert m1["qty_planned_today"] == 100.0
    assert m1["qty_weekly_total"] == 100.0
    assert m1["qty_weekly_remaining"] == 100.0
    # Stock is hidden from team leaders on this screen.
    assert "qty_in_stock" not in m1


def test_part_number_materials_forbidden_when_line_not_assigned(client, seed_users, catalog):
    pn = catalog["part_number_id"]  # 5260 has no assignment for Line A
    r = client.get(f"/part-numbers/{pn}/materials", headers=_auth(client))
    assert r.status_code == 403


def test_part_number_materials_404_for_unknown_pn(client, seed_users, catalog):
    r = client.get("/part-numbers/999999/materials", headers=_auth(client))
    assert r.status_code == 404
