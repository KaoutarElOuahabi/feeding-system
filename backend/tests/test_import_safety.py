"""V1 Step 8 — import safety: prove imports never disturb the historical record.

The feeding system's data-safety promise is that re-running an import (a routine,
sometimes daily, operation) can only rewrite the *live* snapshot tables —
``stock`` / ``materials`` for LT10, and the *in-file dates* of ``daily_plan`` for
the weekly plan. The frozen record of what was actually fed (``feed_history``) and
the live demand (``requests`` / ``request_lines`` / ``scans``) must come through
every import byte-for-byte unchanged. These tests pin that down so a future change
to the import code that breaks the promise fails loudly here.
"""

from datetime import UTC, date, datetime, timedelta

from app.models.feed_history import FeedHistory
from app.models.master_data import DailyPlan
from app.models.requests import Request, RequestLine, RequestLineStatus, Scan
from app.models.stock import Stock
from app.models.users import User
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import select

from tests.conftest import _TestingSession, access_token


def _auth(client: TestClient, personnel_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token(client, personnel_id)}"}


# --- file builders ----------------------------------------------------------
def _make_lt10_file(path, material: str = "0001", qty: float = 99) -> None:
    """A minimal valid LT10 export with one usable stock row."""
    wb = Workbook()
    ws = wb.active
    ws.append(
        [
            "Material", "Storage Type", "Storage Bin", "Storage Unit",
            "Available stock", "Base Unit of Measure", "Batch",
        ]
    )
    ws.append([material, "211", "Z-99", "HU-NEW", qty, "PC", "BNEW"])
    wb.save(path)


def _make_plan_file_for_dates(path, date_qty: dict[datetime, float]) -> None:
    """A valid ROH Planning sheet: one line/PN/material, a column per given date."""
    wb = Workbook()
    ws = wb.active
    ws.title = "ROH Planning"
    dates = list(date_qty.keys())
    ws.append(
        [
            "FERT", "Production line", "ROH & HALB", "Material description",
            "Component Quantity Needed", "Component UoM", *dates,
        ]
    )
    ws.append(["FERT-1", "Line P", "0001", "Bolt", 2, "PC", *date_qty.values()])
    wb.save(path)


def _upload(client, url, path, personnel_id):
    with open(path, "rb") as fh:
        return client.post(
            url,
            files={"file": (path.name, fh, "application/vnd.ms-excel")},
            headers=_auth(client, personnel_id),
        )


# --- full-state snapshots ---------------------------------------------------
def _rows(db, model) -> list[dict]:
    """Every row of a table as column->value dicts (ordered), for before/after diff."""
    return [
        {c.name: getattr(obj, c.name) for c in model.__table__.columns}
        for obj in db.scalars(select(model).order_by(model.id)).all()
    ]


def _snapshot(model) -> list[dict]:
    db = _TestingSession()
    try:
        return _rows(db, model)
    finally:
        db.close()


# --- seeding ----------------------------------------------------------------
def _seed_fed_record(catalog) -> None:
    """A realistic 'already fed' state: an IN_PROGRESS request line with a scan,
    plus two frozen feed_history rows (one wired to the real request/line/scan).

    Gives the import-safety tests something history-shaped to protect.
    """
    db = _TestingSession()
    try:
        line_id = catalog["line_active_id"]
        pn = catalog["part_number_id"]
        tl_id = db.scalar(select(User.id).where(User.personnel_id == "5260"))
        when = datetime.now(UTC).replace(tzinfo=None)

        req = Request(
            production_line_id=line_id, part_number_id=pn,
            requested_by=tl_id, created_at=when,
        )
        rline = RequestLine(
            material_code="M1", quantity=30, qty_fed=30,
            status=RequestLineStatus.IN_PROGRESS,
        )
        req.lines.append(rline)
        db.add(req)
        db.flush()
        scan = Scan(
            request_line_id=rline.id, hu="HU-A01", qty_scanned=30,
            storage_bin="A-01", batch="0000000010", scanned_by=tl_id, scanned_at=when,
        )
        db.add(scan)
        db.flush()

        db.add_all(
            [
                FeedHistory(
                    feed_date=when.date(), material_code="M1", material_desc="Material one",
                    batch="0000000010", hu="HU-A01", qty=30, uom="PC",
                    production_line_id=line_id, production_line="Line A",
                    part_number_id=pn, part_number="PN-1",
                    fed_by=tl_id, fed_by_name="Team Leader", fed_by_personnel_id="5260",
                    fed_at=when, request_id=req.id, request_line_id=rline.id,
                    scan_id=scan.id, qty_requested=30, closed_by=tl_id,
                ),
                # A second, older frozen row with no live references (history outlives
                # the rows it once pointed at).
                FeedHistory(
                    feed_date=when.date() - timedelta(days=10), material_code="0001",
                    batch="OLD", hu="HU-OLD", qty=7, uom="PC", fed_at=when,
                ),
            ]
        )
        db.commit()
    finally:
        db.close()


def _seed_daily_plan(rows: list[tuple[date, float]], line_id: int, pn: int) -> None:
    """Insert daily_plan rows directly (date, qty) for material 0001."""
    db = _TestingSession()
    try:
        for plan_date, qty in rows:
            db.add(
                DailyPlan(
                    plan_date=plan_date, production_line_id=line_id,
                    part_number_id=pn, material_code="0001", qty_needed_today=qty,
                )
            )
        db.commit()
    finally:
        db.close()


# ===========================================================================
# Rule 1: LT10 re-import updates ONLY stock — never feed_history/requests/scans.
# ===========================================================================
def test_lt10_reimport_updates_only_stock_and_never_touches_feed_history(
    client, seed_users, catalog, tmp_path
):
    _seed_fed_record(catalog)
    before = {
        m: _snapshot(m) for m in (FeedHistory, Request, RequestLine, Scan)
    }
    stock_before = _snapshot(Stock)

    path = tmp_path / "lt10.xlsx"
    _make_lt10_file(path)
    assert _upload(client, "/imports/lt10", path, "1000").status_code == 200

    # Stock IS the only thing the LT10 import is allowed to rewrite.
    assert _snapshot(Stock) != stock_before
    # Everything tying back to what was actually fed is byte-for-byte unchanged.
    for model, rows in before.items():
        assert _snapshot(model) == rows, f"{model.__name__} was modified by LT10 import"


def test_logistics_user_can_upload_lt10_and_read_shared_history(client, seed_users, tmp_path):
    path = tmp_path / "lt10-logistics.xlsx"
    _make_lt10_file(path, material="0001", qty=12)

    upload = _upload(client, "/imports/lt10", path, "9001")
    assert upload.status_code == 200, upload.text

    history = client.get("/imports/history", headers=_auth(client, "9001"))
    assert history.status_code == 200, history.text
    assert any(row["source_file"] == path.name and row["import_type"] == "lt10" for row in history.json())


# ===========================================================================
# Rule 2: a mid-week plan re-import only rewrites TODAY/FUTURE — never past days.
# ===========================================================================
def test_plan_reimport_midweek_leaves_past_days_untouched(
    client, seed_users, catalog, tmp_path
):
    today = datetime.now(UTC).date()
    past = today - timedelta(days=3)
    future = today + timedelta(days=2)
    line_id = catalog["line_active_id"]
    pn = catalog["part_number_id"]

    # A week already partly fed: a past day (done), today, and a future day planned.
    _seed_daily_plan([(past, 11), (today, 22), (future, 33)], line_id, pn)
    past_before = next(
        r for r in _snapshot(DailyPlan) if r["plan_date"] == past
    )

    # Mid-week re-plan: the file covers only today onward, with changed quantities.
    path = tmp_path / "replan.xlsx"
    _make_plan_file_for_dates(
        path,
        {
            datetime(today.year, today.month, today.day): 220,
            datetime(future.year, future.month, future.day): 330,
        },
    )
    # 202: the plan import now runs as a background task (it completes before the
    # TestClient call returns, so the snapshot below sees the finished import).
    assert _upload(client, "/imports/plan", path, "1000").status_code == 202

    rows = {r["plan_date"]: r for r in _snapshot(DailyPlan)}
    # The past (already-fed) day is identical — same id, same quantity, not deleted.
    assert rows[past] == past_before
    # Today and the future day were rewritten to the new plan.
    assert float(rows[today]["qty_needed_today"]) == 220.0
    assert float(rows[future]["qty_needed_today"]) == 330.0


# ===========================================================================
# Rule 3: importing a new week's plan is date-scoped — prior weeks are untouched.
# ===========================================================================
def test_plan_import_new_week_does_not_affect_previous_week(
    client, seed_users, tmp_path
):
    week1 = [datetime(2026, 6, 8), datetime(2026, 6, 9)]   # Mon/Tue
    week2 = [datetime(2026, 6, 15), datetime(2026, 6, 16)]  # following Mon/Tue

    p1 = tmp_path / "week1.xlsx"
    _make_plan_file_for_dates(p1, {week1[0]: 10, week1[1]: 20})
    assert _upload(client, "/imports/plan", p1, "1000").status_code == 202
    week1_before = [
        r for r in _snapshot(DailyPlan) if r["plan_date"] in {d.date() for d in week1}
    ]
    assert len(week1_before) == 2  # sanity: week 1 landed

    p2 = tmp_path / "week2.xlsx"
    _make_plan_file_for_dates(p2, {week2[0]: 30, week2[1]: 40})
    assert _upload(client, "/imports/plan", p2, "1000").status_code == 202

    after = {r["plan_date"]: r for r in _snapshot(DailyPlan)}
    # Week 1 rows survive the week-2 import completely unchanged...
    for r in week1_before:
        assert after[r["plan_date"]] == r
    # ...and week 2 was added alongside them, not in place of them.
    assert {d.date() for d in week2} <= set(after)


# ===========================================================================
# Rule 4: feed_history is immutable to EVERY import (plan and LT10 alike).
# ===========================================================================
def test_feed_history_is_immutable_across_plan_and_lt10_imports(
    client, seed_users, catalog, tmp_path
):
    _seed_fed_record(catalog)
    history_before = _snapshot(FeedHistory)
    assert len(history_before) == 2  # sanity: there is history to protect

    plan = tmp_path / "plan.xlsx"
    _make_plan_file_for_dates(plan, {datetime(2026, 6, 8): 100})
    assert _upload(client, "/imports/plan", plan, "1000").status_code == 202
    assert _snapshot(FeedHistory) == history_before, "plan import touched feed_history"

    lt10 = tmp_path / "lt10.xlsx"
    _make_lt10_file(lt10)
    assert _upload(client, "/imports/lt10", lt10, "1000").status_code == 200
    assert _snapshot(FeedHistory) == history_before, "LT10 import touched feed_history"
