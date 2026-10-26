"""Stage E — in-app upload (plan + LT10) and the stock-history view."""

from datetime import UTC, date, datetime, timedelta

from app.models.master_data import DailyPlan
from app.models.requests import Request, RequestLine, RequestLineStatus, Scan
from app.models.stock import Stock
from app.models.users import User
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import select

from app.core.dates import plan_week_range
from app.services.imports import read_plan, upsert_plan
from tests.conftest import _TestingSession, access_token, plan_budget_day


def _auth(client: TestClient, personnel_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token(client, personnel_id)}"}


def _make_plan_file(path) -> None:
    """A minimal valid ROH Planning sheet: 2 materials, one planned day."""
    wb = Workbook()
    ws = wb.active
    ws.title = "ROH Planning"
    plan_day = datetime(2026, 6, 8)  # Monday — must be a datetime header
    ws.append(
        [
            "FERT", "Production line", "ROH & HALB", "Material description",
            "Component Quantity Needed", "Component UoM", plan_day,
        ]
    )
    ws.append(["FERT-1", "Line P", "0001", "Bolt", 2, "PC", 100])
    ws.append(["FERT-1", "Line P", "0002", "Nut", 4, "PC", 50])
    wb.save(path)


def _make_plan_file_material_header(path) -> None:
    """Like _make_plan_file but the FERT column is headed 'Material' (real SAP export)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "ROH Planning"
    plan_day = datetime(2026, 6, 8)
    ws.append(
        [
            "Material", "Production line", "ROH & HALB", "Material description",
            "Component Quantity Needed", "Component UoM", plan_day,
        ]
    )
    ws.append(["FERT-1", "Line P", "0001", "Bolt", 2, "PC", 100])
    ws.append(["FERT-1", "Line P", "0002", "Nut", 4, "PC", 50])
    wb.save(path)


def _make_lt10_file(path) -> None:
    """A minimal valid LT10 export: 3 usable rows (all storage types are kept)."""
    wb = Workbook()
    ws = wb.active
    ws.append(
        [
            "Material", "Storage Type", "Storage Bin", "Storage Unit",
            "Available stock", "Base Unit of Measure", "Batch",
        ]
    )
    ws.append(["0001", "211", "A-01", "HU-1", 10, "PC", "B001"])
    ws.append(["0002", "211", "A-02", "HU-2", 5, "PC", "B002"])
    ws.append(["0003", "981", "A-03", "HU-3", 7, "PC", "B003"])
    wb.save(path)


def _make_bad_file(path) -> None:
    """An Excel file with no ROH Planning sheet and wrong columns."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(["nope", "wrong"])
    ws.append([1, 2])
    wb.save(path)


def _upload(client, url, path, personnel_id):
    with open(path, "rb") as fh:
        return client.post(
            url,
            files={"file": (path.name, fh, "application/vnd.ms-excel")},
            headers=_auth(client, personnel_id),
        )


def _upload_plan_and_wait(client, path, personnel_id) -> dict:
    """Upload a plan (now a background import) and return its terminal status.

    The endpoint returns 202 + job_id; under TestClient the BackgroundTask runs
    before the upload call returns, so a single status poll already sees OK/FAILED.
    """
    resp = _upload(client, "/imports/plan", path, personnel_id)
    assert resp.status_code == 202, resp.text
    job_id = resp.json()["job_id"]
    status_resp = client.get(
        f"/imports/plan/status/{job_id}", headers=_auth(client, personnel_id)
    )
    assert status_resp.status_code == 200, status_resp.text
    return status_resp.json()


# --- LT10 upload ------------------------------------------------------------
def test_lt10_upload_replaces_stock(client, seed_users, make_user, tmp_path):
    make_user("8000", "procurement")
    path = tmp_path / "lt10.xlsx"
    _make_lt10_file(path)

    resp = _upload(client, "/imports/lt10", path, "8000")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "OK"
    assert body["rows_loaded"] == 3
    assert "3 materials" in body["message"]

    db = _TestingSession()
    try:
        total = db.scalar(select(Stock.quantity).where(Stock.material_code == "0001"))
        assert float(total) == 10.0
        assert db.scalar(select(Stock).where(Stock.material_code == "0003")) is not None
    finally:
        db.close()


def test_lt10_refresh_trigger_creates_pending_job(client, seed_users, make_user):
    make_user("8000", "procurement")

    resp = client.post("/imports/lt10/trigger", headers=_auth(client, "8000"))
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["status"] == "PENDING"
    assert body["job_id"] > 0
    assert "queued" in body["message"].lower()

    history = client.get("/imports/history", headers=_auth(client, "8000")).json()
    assert history[0]["import_type"] == "lt10"
    assert history[0]["status"] == "PENDING"


# --- Plan upload ------------------------------------------------------------
def test_plan_upload_loads_daily_plan(client, seed_users, make_user, tmp_path):
    make_user("8000", "procurement")
    path = tmp_path / "plan.xlsx"
    _make_plan_file(path)

    body = _upload_plan_and_wait(client, path, "8000")
    assert body["status"] == "OK"
    assert body["rows_loaded"] == 2  # 2 materials, 1 day
    assert "2 materials" in body["message"]

    db = _TestingSession()
    try:
        rows = db.scalars(select(DailyPlan).where(DailyPlan.material_code == "0001")).all()
        assert len(rows) == 1
        assert float(rows[0].qty_needed_today) == 100.0
    finally:
        db.close()


def test_plan_upload_accepts_material_as_fert_header(client, seed_users, make_user, tmp_path):
    """The real SAP export heads the FERT column 'Material'; it must import the same."""
    make_user("8000", "procurement")
    path = tmp_path / "plan_material.xlsx"
    _make_plan_file_material_header(path)

    body = _upload_plan_and_wait(client, path, "8000")
    assert body["status"] == "OK"
    assert body["rows_loaded"] == 2

    db = _TestingSession()
    try:
        # 'ROH & HALB' is the raw material — FERT ('Material' header) must not leak into it.
        codes = {r.material_code for r in db.scalars(select(DailyPlan)).all()}
        assert codes == {"0001", "0002"}
    finally:
        db.close()


def test_plan_import_summary_reports_week_scope(make_user, tmp_path):
    """Plan imports should report the week they affect, keeping week buckets explicit."""
    make_user("8000", "procurement")
    path = tmp_path / "plan_scope.xlsx"
    _make_plan_file(path)

    daily_df, bom_df = read_plan(str(path))
    db = _TestingSession()
    try:
        summary = upsert_plan(db.connection(), daily_df, bom_df)
        assert summary["week_start"] == date(2026, 6, 8)
        assert summary["week_end"] == date(2026, 6, 14)
        assert summary["weeks_covered"] == 1
        assert summary["replaced_dates"] == [date(2026, 6, 8)]
    finally:
        db.close()


def test_part_numbers_are_flagged_planned_when_active_week_has_plan(client, seed_users, make_user, catalog):
    """A PN should be considered planned when the active week contains plan data."""
    make_user("8000", "admin")
    plan_start, _ = plan_week_range(datetime.now(UTC).date())
    db = _TestingSession()
    try:
        db.add(
            DailyPlan(
                plan_date=plan_start,
                production_line_id=catalog["line_active_id"],
                part_number_id=catalog["part_number_id"],
                material_code="M1",
                qty_needed_today=10,
            )
        )
        db.commit()
    finally:
        db.close()

    resp = client.get(
        f"/part-numbers?line_id={catalog['line_active_id']}",
        headers=_auth(client, "8000"),
    )
    assert resp.status_code == 200, resp.text
    assert any(item["part_number"] == "PN-1" and item["planned_today"] for item in resp.json())


# --- Validation -------------------------------------------------------------
def test_bad_plan_file_does_not_partially_import(client, seed_users, make_user, tmp_path):
    make_user("8000", "procurement")
    path = tmp_path / "bad.xlsx"
    _make_bad_file(path)

    body = _upload_plan_and_wait(client, path, "8000")
    assert body["status"] == "FAILED"
    assert "ROH Planning" in body["message"]

    db = _TestingSession()
    try:
        assert db.scalar(select(DailyPlan)) is None  # nothing imported
    finally:
        db.close()

    # The failed attempt is recorded in the history.
    history = client.get("/imports/history", headers=_auth(client, "8000")).json()
    assert history[0]["status"] == "FAILED"
    assert history[0]["import_type"] == "plan"
    assert history[0]["imported_by_name"] == "User 8000"


def test_plan_status_unknown_job_returns_404(client, seed_users, make_user):
    make_user("8000", "procurement")
    r = client.get("/imports/plan/status/999999", headers=_auth(client, "8000"))
    assert r.status_code == 404


def test_non_excel_upload_rejected(client, seed_users, make_user, tmp_path):
    make_user("8000", "procurement")
    path = tmp_path / "notes.txt"
    path.write_text("hello")
    resp = _upload(client, "/imports/lt10", path, "8000")
    assert resp.status_code == 400
    assert "Excel" in resp.json()["detail"]


# --- History + roles --------------------------------------------------------
def test_history_lists_imports_newest_first(client, seed_users, make_user, tmp_path):
    make_user("8000", "procurement")
    lt10 = tmp_path / "lt10.xlsx"
    plan = tmp_path / "plan.xlsx"
    _make_lt10_file(lt10)
    _make_plan_file(plan)
    _upload(client, "/imports/lt10", lt10, "8000")
    _upload(client, "/imports/plan", plan, "8000")

    history = client.get("/imports/history", headers=_auth(client, "8000")).json()
    assert [h["import_type"] for h in history[:2]] == ["plan", "lt10"]
    assert all(h["status"] == "OK" for h in history[:2])


def test_upload_forbidden_for_team_leader(client, seed_users, tmp_path):
    path = tmp_path / "lt10.xlsx"
    _make_lt10_file(path)
    assert _upload(client, "/imports/lt10", path, "5260").status_code == 403


def test_admin_may_upload(client, seed_users, tmp_path):
    path = tmp_path / "lt10.xlsx"
    _make_lt10_file(path)
    assert _upload(client, "/imports/lt10", path, "1000").status_code == 200


# --- Stock history ----------------------------------------------------------
def _seed_consumption(catalog) -> None:
    """Plan M1 weekly=100, feed 30 of it this week (UNDER); plan nothing for M2."""
    db = _TestingSession()
    try:
        line_id = catalog["line_active_id"]
        pn = catalog["part_number_id"]
        tl_id = db.scalar(select(User.id).where(User.personnel_id == "5260"))

        db.add(
            DailyPlan(
                # In-window day so the weekly planned total is 100 every day (Sundays too).
                plan_date=plan_budget_day(), production_line_id=line_id,
                part_number_id=pn, material_code="M1", qty_needed_today=100,
            )
        )
        req = Request(
            production_line_id=line_id, part_number_id=pn, requested_by=tl_id,
            created_at=datetime.now(UTC).replace(tzinfo=None),
        )
        line = RequestLine(material_code="M1", quantity=30, status=RequestLineStatus.IN_PROGRESS)
        req.lines.append(line)
        db.add(req)
        db.flush()
        db.add(
            Scan(
                request_line_id=line.id, hu="HU-A01", qty_scanned=30,
                storage_bin="A-01", scanned_by=tl_id,
                scanned_at=datetime.now(UTC).replace(tzinfo=None),
            )
        )
        db.commit()
    finally:
        db.close()


def test_stock_history_calculates_starting_and_flag(client, seed_users, catalog):
    """starting = remaining + fed; under-plan consumption is flagged UNDER."""
    _seed_consumption(catalog)
    # catalog gives M1 live stock of 15 (HU-A01=10 + HU-A02=5).
    resp = client.get("/stock/history", headers=_auth(client, "1000"))
    assert resp.status_code == 200, resp.text
    by_code = {r["material_code"]: r for r in resp.json()["rows"]}

    m1 = by_code["M1"]
    assert m1["qty_remaining"] == 15.0
    assert m1["qty_fed"] == 30.0
    assert m1["qty_starting"] == 45.0  # 15 + 30
    assert m1["qty_planned"] == 100.0
    assert m1["flag"] == "UNDER"  # fed 30 <= planned 100


def test_stock_history_requires_allowed_role(client, seed_users):
    assert client.get("/stock/history", headers=_auth(client, "5260")).status_code == 403
    assert client.get("/stock/history", headers=_auth(client, "9001")).status_code == 403
