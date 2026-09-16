"""Phase 6: warehouse queue + scan (logistics role), including the concurrency guard."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import app.models  # noqa: F401
from app.core.database import Base
from app.models.master_data import DailyPlan, Material, ProductionLine
from app.models.master_data import Bom, PartNumber
from app.models.requests import Request, RequestLine, RequestLineStatus, Scan
from app.models.stock import Stock
from app.models.users import User
from app.services import warehouse as warehouse_service
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from tests.conftest import _TestingSession, access_token, plan_seed_dates


def _auth(client: TestClient, personnel_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token(client, personnel_id)}"}


def _create_request_as_tl(client, catalog, materials, qty: float = 1):
    # Per-PN plan so the weekly gate lets these materials through. Seed today (for
    # is_planned) plus an in-window day (for weekly budget) so it works on Sundays too.
    db = _TestingSession()
    try:
        for code in materials:
            for plan_date in plan_seed_dates():
                db.add(
                    DailyPlan(
                        plan_date=plan_date,
                        production_line_id=catalog["line_active_id"],
                        part_number_id=catalog["part_number_id"],
                        material_code=code,
                        qty_needed_today=1000,
                    )
                )
        db.commit()
    finally:
        db.close()

    body = {
        "production_line_id": catalog["line_active_id"],
        "part_number_id": catalog["part_number_id"],
        "lines": [{"material_code": code, "quantity": qty} for code in materials],
    }
    r = client.post("/requests", json=body, headers=_auth(client, "5260"))
    assert r.status_code == 201, r.text
    return r.json()


# --- /warehouse/queue -------------------------------------------------------
def test_queue_requires_auth(client):
    assert client.get("/warehouse/queue").status_code == 401


def test_queue_forbidden_for_team_leader(client, seed_users, catalog):
    r = client.get("/warehouse/queue", headers=_auth(client, "5260"))
    assert r.status_code == 403


def test_material_kpi_requires_auth(client):
    r = client.get("/warehouse/material-kpi?material_code=M1&line_id=1")
    assert r.status_code == 401


def test_material_kpi_forbidden_for_team_leader(client, seed_users, catalog):
    r = client.get(
        f"/warehouse/material-kpi?material_code=M1&line_id={catalog['line_active_id']}",
        headers=_auth(client, "5260"),
    )
    assert r.status_code == 403


def test_material_kpi_returns_live_aggregates(client, seed_users, catalog):
    _create_request_as_tl(client, catalog, ["M1"], qty=4)
    client.post(
        "/warehouse/scan",
        json={"hu": "HU-A01", "qty": 2},
        headers=_auth(client, "9001"),
    )

    r = client.get(
        f"/warehouse/material-kpi?material_code=M1&line_id={catalog['line_active_id']}",
        headers=_auth(client, "9001"),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["stock_qty"] >= 0
    assert body["week_planned"] > 0
    assert body["requested_today"] >= 4.0
    assert body["fed_this_week"] >= 2.0
    assert body["still_to_feed"] == max(body["week_planned"] - body["fed_this_week"], 0.0)


def test_material_kpi_scopes_by_part_number(client, seed_users, catalog):
    line_id = catalog["line_active_id"]
    pn1_id = catalog["part_number_id"]

    db = _TestingSession()
    try:
        pn2 = PartNumber(
            part_number="PN-2",
            production_line_id=line_id,
            description="Second part",
        )
        db.add(pn2)
        db.flush()
        db.add(Bom(part_number_id=pn2.id, material_code="M1", qty_per_unit=1))

        # PN-1 plans 10/week for M1, PN-2 plans 7000/week for M1.
        for plan_date in plan_seed_dates():
            db.add(
                DailyPlan(
                    plan_date=plan_date,
                    production_line_id=line_id,
                    part_number_id=pn1_id,
                    material_code="M1",
                    qty_needed_today=10,
                )
            )
            db.add(
                DailyPlan(
                    plan_date=plan_date,
                    production_line_id=line_id,
                    part_number_id=pn2.id,
                    material_code="M1",
                    qty_needed_today=7000,
                )
            )
        db.commit()

        # Feed only PN-2 so PN-1 "still_to_feed" must not be reduced by PN-2 feed.
        req = Request(
            production_line_id=line_id,
            part_number_id=pn2.id,
            requested_by=2,
            is_planned=True,
        )
        db.add(req)
        db.flush()
        db.add(
            RequestLine(
                request_id=req.id,
                material_code="M1",
                quantity=100,
                qty_fed=25,
                status=RequestLineStatus.IN_PROGRESS,
            )
        )
        db.commit()
    finally:
        db.close()

    r = client.get(
        f"/warehouse/material-kpi?material_code=M1&line_id={line_id}&part_number_id={pn1_id}",
        headers=_auth(client, "9001"),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["week_planned"] > 0
    assert body["fed_this_week"] == 0.0
    assert body["still_to_feed"] == body["week_planned"]


def test_material_kpi_fed_uses_scan_timestamp_not_request_timestamp(client, seed_users, catalog):
    _create_request_as_tl(client, catalog, ["M1"], qty=4)

    # Feed now (this week), then age the request creation date into the past week.
    scan = client.post(
        "/warehouse/scan",
        json={"hu": "HU-A01", "qty": 2},
        headers=_auth(client, "9001"),
    )
    assert scan.status_code == 200, scan.text

    db = _TestingSession()
    try:
        req = db.scalar(select(Request).order_by(Request.id.desc()).limit(1))
        assert req is not None
        req.created_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=9)
        db.commit()
    finally:
        db.close()

    r = client.get(
        f"/warehouse/material-kpi?material_code=M1&line_id={catalog['line_active_id']}",
        headers=_auth(client, "9001"),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["fed_this_week"] >= 2.0


def test_queue_returns_sent_lines_with_stock(client, seed_users, catalog):
    _create_request_as_tl(client, catalog, ["M1", "M2"])
    r = client.get(
        f"/warehouse/queue?line_id={catalog['line_active_id']}", headers=_auth(client, "9001")
    )
    assert r.status_code == 200
    by_code = {item["material_code"]: item for item in r.json()}
    assert set(by_code) == {"M1", "M2"}
    assert all(item["status"] == "SENT" for item in by_code.values())
    assert by_code["M1"]["qty_in_stock"] == 15.0  # 10 + 5 from catalog
    assert by_code["M2"]["qty_in_stock"] == 0.0
    assert by_code["M1"]["qty_requested"] == 1.0
    assert by_code["M1"]["production_line_id"] == catalog["line_active_id"]


def test_queue_status_filter(client, seed_users, catalog):
    """Queue defaults to OPEN (SENT + IN_PROGRESS) and respects ?status= filters."""
    _create_request_as_tl(client, catalog, ["M1", "M2"])
    line = catalog["line_active_id"]
    logistics = _auth(client, "9001")

    # Default (no status param) -> OPEN: both lines, both still SENT.
    default_q = client.get(f"/warehouse/queue?line_id={line}", headers=logistics).json()
    assert {i["material_code"] for i in default_q} == {"M1", "M2"}
    assert all(i["status"] == "SENT" for i in default_q)

    # Scan an HU box of M1 -> that line becomes IN_PROGRESS.
    client.post("/warehouse/scan", json={"hu": "HU-A01"}, headers=logistics)

    # Default OPEN still shows BOTH (M1 now preparing, M2 still sent) — the line
    # stays on the board with its live progress.
    open_q = client.get(f"/warehouse/queue?line_id={line}", headers=logistics).json()
    assert {i["material_code"]: i["status"] for i in open_q} == {
        "M1": "IN_PROGRESS",
        "M2": "SENT",
    }

    # ?status=SENT now returns only M2.
    sent = client.get(
        f"/warehouse/queue?line_id={line}&status=SENT", headers=logistics
    ).json()
    assert {i["material_code"] for i in sent} == {"M2"}

    # ?status=IN_PROGRESS returns the prepared M1.
    in_progress = client.get(
        f"/warehouse/queue?line_id={line}&status=IN_PROGRESS", headers=logistics
    ).json()
    assert {i["material_code"] for i in in_progress} == {"M1"}
    assert all(i["status"] == "IN_PROGRESS" for i in in_progress)

    # ?status=DONE is empty (nothing closed yet).
    done = client.get(
        f"/warehouse/queue?line_id={line}&status=DONE", headers=logistics
    ).json()
    assert done == []


def test_mark_no_stock_removes_line_from_open_queue_and_tracks_history(client, seed_users, catalog):
    _create_request_as_tl(client, catalog, ["M1"])
    line_id = catalog["line_active_id"]
    logistics = _auth(client, "9001")

    open_before = client.get(f"/warehouse/queue?line_id={line_id}", headers=logistics)
    assert open_before.status_code == 200
    m1 = next(item for item in open_before.json() if item["material_code"] == "M1")

    mark = client.patch(
        f"/warehouse/request-lines/{m1['request_line_id']}/no-stock",
        json={"reason": "Checked WH + WIP, no available HU"},
        headers=logistics,
    )
    assert mark.status_code == 200, mark.text
    assert mark.json()["status"] == "NO_STOCK"

    open_after = client.get(f"/warehouse/queue?line_id={line_id}", headers=logistics)
    assert open_after.status_code == 200
    assert all(item["request_line_id"] != m1["request_line_id"] for item in open_after.json())

    no_stock_queue = client.get(
        f"/warehouse/queue?line_id={line_id}&status=NO_STOCK", headers=logistics
    )
    assert no_stock_queue.status_code == 200
    assert {item["request_line_id"] for item in no_stock_queue.json()} == {m1["request_line_id"]}

    history = client.get("/warehouse/no-stock-history", headers=logistics)
    assert history.status_code == 200, history.text
    row = next(item for item in history.json() if item["request_line_id"] == m1["request_line_id"])
    assert row["no_stock_reason"] == "Checked WH + WIP, no available HU"
    assert row["no_stock_by_name"]


def test_mark_no_stock_requires_non_empty_reason(client, seed_users, catalog):
    _create_request_as_tl(client, catalog, ["M1"])
    logistics = _auth(client, "9001")
    queue = client.get("/warehouse/queue", headers=logistics)
    req_line_id = queue.json()[0]["request_line_id"]

    r = client.patch(
        f"/warehouse/request-lines/{req_line_id}/no-stock",
        json={"reason": "   "},
        headers=logistics,
    )
    assert r.status_code == 422


# --- /warehouse/scan --------------------------------------------------------
def test_scan_requires_auth(client):
    r = client.post("/warehouse/scan", json={"hu": "HU-A01"})
    assert r.status_code == 401


def test_scan_forbidden_for_team_leader(client, seed_users, catalog):
    _create_request_as_tl(client, catalog, ["M1"])
    r = client.post(
        "/warehouse/scan",
        json={"hu": "HU-A01"},
        headers=_auth(client, "5260"),
    )
    assert r.status_code == 403


def test_scan_marks_line_in_progress(client, seed_users, catalog):
    """Scanning an HU box feeds its material's line: qty_fed grows, status -> IN_PROGRESS."""
    _create_request_as_tl(client, catalog, ["M1"], qty=10)
    r = client.post(
        "/warehouse/scan",
        json={"hu": "HU-A01", "qty": 4},
        headers=_auth(client, "9001"),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "IN_PROGRESS"
    assert body["material_code"] == "M1"
    assert body["hu"] == "HU-A01"
    assert body["storage_bin"] == "A-01"
    assert body["qty_scanned"] == 4.0
    assert body["qty_fed"] == 4.0

    # It leaves the SENT filter but stays on the default OPEN board (IN_PROGRESS).
    line = catalog["line_active_id"]
    sent = client.get(f"/warehouse/queue?line_id={line}&status=SENT", headers=_auth(client, "9001"))
    assert "M1" not in {item["material_code"] for item in sent.json()}
    open_q = client.get(f"/warehouse/queue?line_id={line}", headers=_auth(client, "9001")).json()
    m1 = next(i for i in open_q if i["material_code"] == "M1")
    assert m1["status"] == "IN_PROGRESS"
    assert m1["qty_fed"] == 4.0


def test_scan_rejects_overscan_then_emptied_hu(client, seed_users, catalog):
    """Guards on a box: can't feed more than it holds, and an emptied HU can't be re-fed."""
    # Request 10 so feeding the whole 10-unit box isn't capped by the over-feed guard.
    _create_request_as_tl(client, catalog, ["M1"], qty=10)
    headers = _auth(client, "9001")

    # HU-A01 holds 10 — asking for 11 is rejected.
    over = client.post("/warehouse/scan", json={"hu": "HU-A01", "qty": 11}, headers=headers)
    assert over.status_code == 400

    # Feed the whole box (qty omitted -> all 10), draining it.
    first = client.post("/warehouse/scan", json={"hu": "HU-A01"}, headers=headers)
    assert first.status_code == 200
    assert first.json()["qty_scanned"] == 10.0

    # The box is now empty, so scanning it again is a 404 (no stock on that HU).
    second = client.post("/warehouse/scan", json={"hu": "HU-A01"}, headers=headers)
    assert second.status_code == 404


def test_scan_caps_over_feed_to_remaining_need(client, seed_users, catalog):
    """Over-feed guard: a box holding more than needed feeds only the remaining need.

    Prevents the pre-guard bug where the whole box was fed (e.g. 2631 for a request
    of 100). The excess stays in the box; stock is decremented only by what was fed.
    """
    _create_request_as_tl(client, catalog, ["M1"], qty=2)  # need 2; HU-A01 holds 10
    headers = _auth(client, "9001")

    r = client.post("/warehouse/scan", json={"hu": "HU-A01"}, headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["qty_scanned"] == 2.0  # capped to the remaining need, not 10
    assert body["qty_fed"] == 2.0
    assert body["over_fed_capped"] is True
    assert body["qty_left_in_box"] == 8.0

    # Only the needed 2 left the box (8 of the original 10 remain in stock).
    db = _TestingSession()
    try:
        box = db.scalar(select(Stock).where(Stock.hu == "HU-A01"))
        assert float(box.quantity) == 8.0
    finally:
        db.close()


def test_scan_blocks_when_already_fully_fed(client, seed_users, catalog):
    """A line already at its requested qty takes nothing more — the scan is rejected."""
    _create_request_as_tl(client, catalog, ["M1"], qty=2)
    headers = _auth(client, "9001")

    first = client.post("/warehouse/scan", json={"hu": "HU-A01", "qty": 2}, headers=headers)
    assert first.status_code == 200
    assert first.json()["qty_fed"] == 2.0

    # Fully fed now — another scan for M1 is refused (nothing more needed).
    again = client.post("/warehouse/scan", json={"hu": "HU-A01", "qty": 1}, headers=headers)
    assert again.status_code == 409
    assert "already fully fed" in again.json()["detail"]


def test_scan_skips_older_open_line_that_is_already_fully_fed(client, seed_users, catalog):
    """A complete stale line must not block a newer request for the same material."""
    first = _create_request_as_tl(client, catalog, ["M1"], qty=2)
    second_response = client.post(
        "/requests",
        json={
            "production_line_id": catalog["line_active_id"],
            "part_number_id": catalog["part_number_id"],
            "lines": [{"material_code": "M1", "quantity": 4}],
        },
        headers=_auth(client, "5260"),
    )
    assert second_response.status_code == 201, second_response.text
    second = second_response.json()
    headers = _auth(client, "9001")

    completed = client.post(
        "/warehouse/scan",
        json={"hu": "HU-A01", "qty": 2},
        headers=headers,
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["request_line_id"] == first["lines"][0]["id"]

    next_scan = client.post(
        "/warehouse/scan",
        json={"hu": "HU-A01", "qty": 1},
        headers=headers,
    )
    assert next_scan.status_code == 200, next_scan.text
    assert next_scan.json()["request_line_id"] == second["lines"][0]["id"]
    assert next_scan.json()["qty_fed"] == 1.0


def test_manual_box_feeds_untracked_stock_capped(client, seed_users, catalog):
    """Manual HU add (box not in stock) feeds a line, capped to the remaining need.

    For old/leftover stock not in the latest LT10 import — there's no Stock row, so
    tracked stock is untouched, but the feed is recorded and the over-feed guard
    still caps it.
    """
    req = _create_request_as_tl(client, catalog, ["M1"], qty=2)  # need 2
    rl_id = req["lines"][0]["id"]
    procurement_headers = _auth(client, "1000")
    logistics_headers = _auth(client, "9001")

    r = client.post(
        f"/warehouse/request-lines/{rl_id}/manual-box",
        json={"hu": "MANUAL-OLD-1", "batch": "MAN-B-01", "qty": 10},  # HU not in stock
        headers=procurement_headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["qty_scanned"] == 2.0  # capped to the remaining need
    assert body["qty_fed"] == 2.0
    assert body["over_fed_capped"] is True
    assert body["qty_left_in_box"] == 8.0
    assert body["status"] == "IN_PROGRESS"

    # Recorded as a scan (traceability) with the manual HU.
    scans = client.get(f"/warehouse/request-lines/{rl_id}/scans", headers=logistics_headers).json()
    assert any(s["hu"] == "MANUAL-OLD-1" for s in scans)

    # Tracked stock (HU-A01 = 10) is untouched — the manual box was never in stock.
    db = _TestingSession()
    try:
        box = db.scalar(select(Stock).where(Stock.hu == "HU-A01"))
        assert float(box.quantity) == 10.0
    finally:
        db.close()


def test_manual_box_blocks_when_already_fully_fed(client, seed_users, catalog):
    """A manual add into a fully-fed line is refused, like a scan."""
    req = _create_request_as_tl(client, catalog, ["M1"], qty=2)
    rl_id = req["lines"][0]["id"]
    headers = _auth(client, "1000")

    first = client.post(
        f"/warehouse/request-lines/{rl_id}/manual-box",
        json={"hu": "MANUAL-1", "batch": "MAN-B-02", "qty": 2},
        headers=headers,
    )
    assert first.status_code == 200
    assert first.json()["qty_fed"] == 2.0

    again = client.post(
        f"/warehouse/request-lines/{rl_id}/manual-box",
        json={"hu": "MANUAL-2", "batch": "MAN-B-03", "qty": 1},
        headers=headers,
    )
    assert again.status_code == 409
    assert "already fully fed" in again.json()["detail"]


def test_manual_box_forbidden_for_team_leader(client, seed_users, catalog):
    req = _create_request_as_tl(client, catalog, ["M1"], qty=2)
    rl_id = req["lines"][0]["id"]
    r = client.post(
        f"/warehouse/request-lines/{rl_id}/manual-box",
        json={"hu": "MANUAL-1", "batch": "MAN-B-04", "qty": 1},
        headers=_auth(client, "5260"),
    )
    assert r.status_code == 403


def test_manual_box_forbidden_for_logistics(client, seed_users, catalog):
    req = _create_request_as_tl(client, catalog, ["M1"], qty=2)
    rl_id = req["lines"][0]["id"]
    r = client.post(
        f"/warehouse/request-lines/{rl_id}/manual-box",
        json={"hu": "MANUAL-1", "batch": "MAN-B-LOG", "qty": 1},
        headers=_auth(client, "9001"),
    )
    assert r.status_code == 403


def test_scan_unknown_hu_returns_404(client, seed_users, catalog):
    _create_request_as_tl(client, catalog, ["M1"])
    r = client.post(
        "/warehouse/scan",
        json={"hu": "NO-SUCH-HU"},
        headers=_auth(client, "9001"),
    )
    assert r.status_code == 404


def test_scan_rejects_material_code_as_hu(client, seed_users, catalog):
    _create_request_as_tl(client, catalog, ["M1"], qty=2)
    r = client.post(
        "/warehouse/scan",
        json={"hu": "M1"},
        headers=_auth(client, "9001"),
    )
    assert r.status_code == 400
    assert "looks like a material code" in r.json()["detail"]


def test_manual_box_rejects_material_code_as_hu(client, seed_users, catalog):
    req = _create_request_as_tl(client, catalog, ["M1"], qty=2)
    rl_id = req["lines"][0]["id"]
    r = client.post(
        f"/warehouse/request-lines/{rl_id}/manual-box",
        json={"hu": "M1", "batch": "MAN-B-05", "qty": 1},
        headers=_auth(client, "1000"),
    )
    assert r.status_code == 400
    assert "looks like a material code" in r.json()["detail"]


# --- concurrency guard (real threads, file-backed SQLite) -------------------
def test_concurrent_scans_only_one_succeeds(tmp_path):
    """Two threads scan the same single-unit HU box at once; exactly one wins."""
    db_file = tmp_path / "race.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 10},
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False, class_=Session)

    setup = session_factory()
    try:
        user = User(personnel_id="L1", full_name="Logi", role="logistics", password_hash="x")
        line = ProductionLine(name="Race line", is_active=True)
        material = Material(material_code="RACE", description="race material")
        setup.add_all([user, line, material])
        setup.flush()
        # A single box holding exactly one unit — only one scan can consume it.
        setup.add(Stock(material_code="RACE", storage_bin="R-01", hu="RACE-HU", quantity=1))
        request = Request(production_line_id=line.id, requested_by=user.id)
        setup.add(request)
        setup.flush()
        setup.add(
            RequestLine(
                request_id=request.id,
                material_code="RACE",
                quantity=1,
                status=RequestLineStatus.SENT,
            )
        )
        setup.commit()
        user_id = user.id
    finally:
        setup.close()

    barrier = threading.Barrier(2)
    outcomes: list[tuple[str, object]] = []

    def worker() -> None:
        db = session_factory()
        try:
            current = db.get(User, user_id)
            barrier.wait()  # release both threads together
            warehouse_service.scan_hu(db, current, "RACE-HU")
            outcomes.append(("ok", None))
        except HTTPException as exc:
            outcomes.append(("http", exc.status_code))
        except Exception as exc:  # pragma: no cover - surfaces unexpected failures
            outcomes.append(("error", repr(exc)))
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker), pool.submit(worker)]
        for future in futures:
            future.result()

    successes = [o for o in outcomes if o[0] == "ok"]
    conflicts = [o for o in outcomes if o[0] == "http" and o[1] == 409]
    assert len(successes) == 1, outcomes
    assert len(conflicts) == 1, outcomes

    # Final state: exactly one line, now IN_PROGRESS.
    check = session_factory()
    try:
        line_row = check.scalar(select(RequestLine).where(RequestLine.material_code == "RACE"))
        assert line_row.status == RequestLineStatus.IN_PROGRESS
    finally:
        check.close()
    engine.dispose()


# --- scan corrections: remove (undo) + edit (V1 Step 4) ---------------------
def _stock_qty(hu: str) -> float:
    db = _TestingSession()
    try:
        box = db.scalar(select(Stock).where(Stock.hu == hu))
        return float(box.quantity) if box else 0.0
    finally:
        db.close()


def test_undo_scan_restores_stock_and_reopens_line(client, seed_users, catalog):
    """Removing the only scan puts stock back and returns the line to SENT (qty_fed 0)."""
    req = _create_request_as_tl(client, catalog, ["M1"], qty=10)
    rl_id = req["lines"][0]["id"]
    headers = _auth(client, "9001")

    scan = client.post("/warehouse/scan", json={"hu": "HU-A01", "qty": 4}, headers=headers)
    assert scan.status_code == 200, scan.text
    scan_id = scan.json()["scan_id"]
    assert _stock_qty("HU-A01") == 6.0  # 10 - 4 fed

    undo = client.post(f"/warehouse/scans/{scan_id}/undo", headers=headers)
    assert undo.status_code == 200, undo.text
    body = undo.json()
    assert body["qty_fed"] == 0.0
    assert body["status"] == "SENT"
    assert _stock_qty("HU-A01") == 10.0  # fully restored

    # Never hard-deleted: the scan is gone from the active list but voided in the row.
    scans = client.get(f"/warehouse/request-lines/{rl_id}/scans", headers=headers).json()
    assert all(s["scan_id"] != scan_id for s in scans)
    db = _TestingSession()
    try:
        row = db.get(Scan, scan_id)
        assert row.voided is True and row.voided_by is not None and row.voided_at is not None
    finally:
        db.close()


def test_undo_manual_box_materializes_tracked_stock(client, seed_users, catalog):
    """Removing a manual (untracked) box gives its qty back as a real Stock row."""
    req = _create_request_as_tl(client, catalog, ["M1"], qty=10)
    rl_id = req["lines"][0]["id"]
    procurement_headers = _auth(client, "1000")
    logistics_headers = _auth(client, "9001")

    add = client.post(
        f"/warehouse/request-lines/{rl_id}/manual-box",
        json={"hu": "MANUAL-OLD-9", "batch": "MAN-B-09", "qty": 3},
        headers=procurement_headers,
    )
    assert add.status_code == 200, add.text
    scan_id = add.json()["scan_id"]
    assert _stock_qty("MANUAL-OLD-9") == 0.0  # was never in stock

    undo = client.post(f"/warehouse/scans/{scan_id}/undo", headers=logistics_headers)
    assert undo.status_code == 200, undo.text
    assert _stock_qty("MANUAL-OLD-9") == 3.0  # materialised on give-back


def test_edit_scan_increase_pulls_more_from_box(client, seed_users, catalog):
    """Editing a scan up feeds the delta from the same box and stamps who/when."""
    req = _create_request_as_tl(client, catalog, ["M1"], qty=10)
    rl_id = req["lines"][0]["id"]
    headers = _auth(client, "9001")

    scan = client.post("/warehouse/scan", json={"hu": "HU-A01", "qty": 3}, headers=headers)
    scan_id = scan.json()["scan_id"]
    assert _stock_qty("HU-A01") == 7.0

    r = client.patch(f"/warehouse/scans/{scan_id}", json={"qty": 5}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["qty_scanned"] == 5.0
    assert r.json()["qty_fed"] == 5.0
    assert _stock_qty("HU-A01") == 5.0  # 2 more pulled

    scans = client.get(f"/warehouse/request-lines/{rl_id}/scans", headers=headers).json()
    edited = next(s for s in scans if s["scan_id"] == scan_id)
    assert edited["qty_scanned"] == 5.0
    assert edited["edited_at"] is not None  # audit: when


def test_edit_scan_decrease_gives_stock_back(client, seed_users, catalog):
    """Editing a scan down returns the delta to the box."""
    _create_request_as_tl(client, catalog, ["M1"], qty=10)
    headers = _auth(client, "9001")

    scan = client.post("/warehouse/scan", json={"hu": "HU-A01", "qty": 6}, headers=headers)
    scan_id = scan.json()["scan_id"]
    assert _stock_qty("HU-A01") == 4.0

    r = client.patch(f"/warehouse/scans/{scan_id}", json={"qty": 2}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["qty_fed"] == 2.0
    assert _stock_qty("HU-A01") == 8.0  # 4 given back


def test_edit_scan_blocks_over_feed(client, seed_users, catalog):
    """An edit can't push the line past what was requested."""
    _create_request_as_tl(client, catalog, ["M1"], qty=5)
    headers = _auth(client, "9001")

    scan = client.post("/warehouse/scan", json={"hu": "HU-A01", "qty": 3}, headers=headers)
    scan_id = scan.json()["scan_id"]

    r = client.patch(f"/warehouse/scans/{scan_id}", json={"qty": 6}, headers=headers)
    assert r.status_code == 409
    assert "over-feed" in r.json()["detail"]
    assert _stock_qty("HU-A01") == 7.0  # unchanged (still only the original 3 fed)


def test_edit_scan_forbidden_for_team_leader(client, seed_users, catalog):
    _create_request_as_tl(client, catalog, ["M1"], qty=10)
    scan = client.post(
        "/warehouse/scan", json={"hu": "HU-A01", "qty": 3}, headers=_auth(client, "9001")
    )
    scan_id = scan.json()["scan_id"]
    r = client.patch(
        f"/warehouse/scans/{scan_id}", json={"qty": 4}, headers=_auth(client, "5260")
    )
    assert r.status_code == 403


# --- feed_history: permanent frozen feed record (V1 Step 5) ------------------
def _feed_history(client, rl_id: int) -> list[dict]:
    rows = client.get("/warehouse/feed-history", headers=_auth(client, "9001")).json()
    return [h for h in rows if h["request_line_id"] == rl_id]


def test_mark_done_freezes_one_feed_history_row_per_scan(client, seed_users, catalog):
    """Closing a line writes a frozen feed_history row per fed box, with full detail."""
    req = _create_request_as_tl(client, catalog, ["M1"], qty=10)
    rl_id = req["lines"][0]["id"]
    headers = _auth(client, "9001")

    client.post("/warehouse/scan", json={"hu": "HU-A01", "qty": 4}, headers=headers)
    client.post("/warehouse/scan", json={"hu": "HU-A02", "qty": 5}, headers=headers)

    assert _feed_history(client, rl_id) == []  # nothing frozen until done

    done = client.patch(f"/warehouse/request-lines/{rl_id}/done", headers=headers)
    assert done.status_code == 200, done.text

    rows = {h["hu"]: h for h in _feed_history(client, rl_id)}
    assert set(rows) == {"HU-A01", "HU-A02"}
    assert rows["HU-A01"]["qty"] == 4.0
    assert rows["HU-A02"]["qty"] == 5.0
    for h in rows.values():
        assert h["material_code"] == "M1"
        assert h["production_line"] is not None  # frozen line name
        assert h["fed_by_name"] is not None  # who fed
        assert h["fed_by_personnel_id"] == "9001"
        assert h["fed_at"] is not None and h["feed_date"] is not None  # when
        assert h["qty_requested"] == 10.0


def test_voided_scan_excluded_from_feed_history(client, seed_users, catalog):
    """A removed (voided) scan is never frozen — only what was actually fed."""
    req = _create_request_as_tl(client, catalog, ["M1"], qty=10)
    rl_id = req["lines"][0]["id"]
    headers = _auth(client, "9001")

    s1 = client.post("/warehouse/scan", json={"hu": "HU-A01", "qty": 4}, headers=headers)
    client.post("/warehouse/scan", json={"hu": "HU-A02", "qty": 5}, headers=headers)
    client.post(f"/warehouse/scans/{s1.json()['scan_id']}/undo", headers=headers)  # remove HU-A01

    client.patch(f"/warehouse/request-lines/{rl_id}/done", headers=headers)

    rows = _feed_history(client, rl_id)
    assert len(rows) == 1
    assert rows[0]["hu"] == "HU-A02" and rows[0]["qty"] == 5.0


def test_feed_history_survives_lt10_reimport(client, seed_users, catalog):
    """The key guarantee: a fresh LT10 import wipes/reloads stock but NEVER the history."""
    import pandas as pd
    from app.services import imports

    req = _create_request_as_tl(client, catalog, ["M1"], qty=10)
    rl_id = req["lines"][0]["id"]
    headers = _auth(client, "9001")

    client.post("/warehouse/scan", json={"hu": "HU-A01", "qty": 4}, headers=headers)
    client.patch(f"/warehouse/request-lines/{rl_id}/done", headers=headers)

    before = _feed_history(client, rl_id)
    assert len(before) == 1

    # Re-import a brand-new LT10 snapshot: zeroes existing stock and loads a new box.
    df = pd.DataFrame(
        [{
            "material_code": "M1", "storage_type": "100", "storage_bin": "BIN-NEW",
            "hu": "FRESH-HU", "batch": "0000000099", "quantity": 999.0, "uom": "PC",
        }]
    )
    db = _TestingSession()
    try:
        imports.upsert_stock(db.connection(), df)
        db.commit()
    finally:
        db.close()

    # Stock really was replaced: old HU-A01 zeroed, the fresh box present.
    db = _TestingSession()
    try:
        assert float(db.scalar(select(Stock.quantity).where(Stock.hu == "FRESH-HU"))) == 999.0
        old = db.scalar(select(Stock.quantity).where(Stock.hu == "HU-A01"))
        assert old is None or float(old) == 0.0
    finally:
        db.close()

    # ...but the frozen feed record is byte-for-byte untouched.
    after = _feed_history(client, rl_id)
    assert after == before


def test_feed_history_filter_by_material(client, seed_users, catalog):
    """The read endpoint filters by material across the frozen record."""
    req = _create_request_as_tl(client, catalog, ["M1"], qty=3)
    rl_id = req["lines"][0]["id"]
    headers = _auth(client, "9001")
    client.post("/warehouse/scan", json={"hu": "HU-A01", "qty": 3}, headers=headers)
    client.patch(f"/warehouse/request-lines/{rl_id}/done", headers=headers)

    hit = client.get("/warehouse/feed-history?material=M1", headers=headers).json()
    assert any(h["request_line_id"] == rl_id for h in hit)
    miss = client.get("/warehouse/feed-history?material=NOPE", headers=headers).json()
    assert miss == []


def test_feed_history_forbidden_for_team_leader(client, seed_users, catalog):
    assert client.get("/warehouse/feed-history", headers=_auth(client, "5260")).status_code == 403


# --- V1 Step 6: unplanned requests route to their own queue ------------------
def _create_unplanned_request(client, catalog, material: str, qty: float = 1) -> tuple[int, int]:
    """POST a request on the catalog PN with NO plan today -> unplanned.
    
    Returns (request_id, line_id). V2: unplanned requests are created with 
    unplanned_status="PENDING", requiring procurement approval before they 
    appear in the warehouse queue.
    """
    body = {
        "production_line_id": catalog["line_active_id"],
        "part_number_id": catalog["part_number_id"],
        "lines": [{"material_code": material, "quantity": qty}],
    }
    r = client.post("/requests", json=body, headers=_auth(client, "5260"))
    assert r.status_code == 201, r.text
    assert r.json()["is_planned"] is False
    return r.json()["id"], r.json()["lines"][0]["id"]


def test_queue_planned_filter_separates_unplanned(client, seed_users, catalog):
    """planned=true hides unplanned lines; planned=false shows only them (after approval)."""
    headers = _auth(client, "9001")

    # Unplanned first (no plan exists yet for the PN) — needs approval.
    unplanned_req_id, unplanned_rl = _create_unplanned_request(client, catalog, "M1", qty=1)
    
    # Approve the unplanned request so it appears in queue
    client.post(f"/warehouse/requests/{unplanned_req_id}/approve", headers=_auth(client, "1000"))

    # Then a planned request (adds a plan for the PN today -> is_planned true).
    planned = _create_request_as_tl(client, catalog, ["M2"], qty=1)
    planned_rl = planned["lines"][0]["id"]

    planned_q = client.get("/warehouse/queue?planned=true", headers=headers).json()
    planned_ids = {i["request_line_id"] for i in planned_q}
    assert planned_rl in planned_ids
    assert unplanned_rl not in planned_ids
    assert all(i["is_planned"] for i in planned_q)

    unplanned_q = client.get("/warehouse/queue?planned=false", headers=headers).json()
    unplanned_ids = {i["request_line_id"] for i in unplanned_q}
    assert unplanned_rl in unplanned_ids
    assert planned_rl not in unplanned_ids
    assert all(not i["is_planned"] for i in unplanned_q)

    # No planned filter -> both are returned (the scan workspace sees everything).
    both = client.get("/warehouse/queue", headers=headers).json()
    both_ids = {i["request_line_id"] for i in both}
    assert {planned_rl, unplanned_rl} <= both_ids


def test_history_flags_unplanned_request(client, seed_users, catalog):
    """An unplanned request carries is_planned=false through to the history view."""
    unplanned_req_id, unplanned_rl = _create_unplanned_request(client, catalog, "M1", qty=1)
    
    # Approve the unplanned request before scanning
    client.post(f"/warehouse/requests/{unplanned_req_id}/approve", headers=_auth(client, "1000"))
    
    client.post("/warehouse/scan", json={"hu": "HU-A01", "qty": 1}, headers=_auth(client, "9001"))

    hist = client.get("/warehouse/history", headers=_auth(client, "9001")).json()
    row = next(h for h in hist if h["request_line_id"] == unplanned_rl)
    assert row["is_planned"] is False


def test_history_filters_no_stock_and_date_range(client, seed_users, catalog):
    """History supports NO_STOCK result filter and date-range parameters."""
    _create_request_as_tl(client, catalog, ["M1"], qty=2)
    logistics = _auth(client, "9001")

    queue = client.get("/warehouse/queue", headers=logistics)
    assert queue.status_code == 200, queue.text
    request_line_id = queue.json()[0]["request_line_id"]

    mark = client.patch(
        f"/warehouse/request-lines/{request_line_id}/no-stock",
        json={"reason": "Not found in WH"},
        headers=logistics,
    )
    assert mark.status_code == 200, mark.text

    today = datetime.now(UTC).date().isoformat()
    hist = client.get(
        f"/warehouse/history?result=NO_STOCK&day_from={today}&day_to={today}",
        headers=logistics,
    )
    assert hist.status_code == 200, hist.text
    rows = hist.json()
    assert any(r["request_line_id"] == request_line_id for r in rows)
