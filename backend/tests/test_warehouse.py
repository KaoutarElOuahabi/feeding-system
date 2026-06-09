"""Phase 6: warehouse queue + scan (logistics role), including the concurrency guard."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import app.models  # noqa: F401
from app.core.database import Base
from app.models.master_data import DailyPlan, Material, ProductionLine
from app.models.requests import Request, RequestLine, RequestLineStatus
from app.models.users import User
from app.services import warehouse as warehouse_service
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from tests.conftest import _TestingSession, access_token


def _auth(client: TestClient, personnel_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token(client, personnel_id)}"}


def _create_request_as_tl(client, catalog, materials):
    # Per-PN plan so the weekly gate lets these materials through.
    db = _TestingSession()
    try:
        today = datetime.now(UTC).date()
        for code in materials:
            db.add(
                DailyPlan(
                    plan_date=today,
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
        "lines": [{"material_code": code, "quantity": 1} for code in materials],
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
    """Queue defaults to SENT but respects ?status= for other lifecycle states."""
    _create_request_as_tl(client, catalog, ["M1", "M2"])
    line = catalog["line_active_id"]
    logistics = _auth(client, "9001")

    # Default (no status param) -> SENT lines.
    default_q = client.get(f"/warehouse/queue?line_id={line}", headers=logistics).json()
    assert {i["material_code"] for i in default_q} == {"M1", "M2"}
    assert all(i["status"] == "SENT" for i in default_q)

    # Prepare M1 -> it becomes IN_PROGRESS.
    client.post(
        "/warehouse/scan",
        json={"material_code": "M1", "storage_unit": "BIN-1"},
        headers=logistics,
    )

    # ?status=SENT now returns only M2.
    sent = client.get(
        f"/warehouse/queue?line_id={line}&status=SENT", headers=logistics
    ).json()
    assert {i["material_code"] for i in sent} == {"M2"}

    # ?status=IN_PROGRESS returns the prepared M1 (what logistics already did).
    in_progress = client.get(
        f"/warehouse/queue?line_id={line}&status=IN_PROGRESS", headers=logistics
    ).json()
    assert {i["material_code"] for i in in_progress} == {"M1"}
    assert all(i["status"] == "IN_PROGRESS" for i in in_progress)

    # ?status=CONFIRMED is empty (nothing received yet).
    confirmed = client.get(
        f"/warehouse/queue?line_id={line}&status=CONFIRMED", headers=logistics
    ).json()
    assert confirmed == []


# --- /warehouse/scan --------------------------------------------------------
def test_scan_requires_auth(client):
    r = client.post("/warehouse/scan", json={"material_code": "M1", "storage_unit": "B1"})
    assert r.status_code == 401


def test_scan_forbidden_for_team_leader(client, seed_users, catalog):
    _create_request_as_tl(client, catalog, ["M1"])
    r = client.post(
        "/warehouse/scan",
        json={"material_code": "M1", "storage_unit": "B1"},
        headers=_auth(client, "5260"),
    )
    assert r.status_code == 403


def test_scan_marks_line_in_progress(client, seed_users, catalog):
    _create_request_as_tl(client, catalog, ["M1"])
    r = client.post(
        "/warehouse/scan",
        json={"material_code": "M1", "storage_unit": "BIN-1"},
        headers=_auth(client, "9001"),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "IN_PROGRESS"
    assert body["storage_unit"] == "BIN-1"
    assert body["prepared_by"] is not None
    assert body["prepared_at"] is not None

    # The line drops out of the SENT queue afterwards.
    queue = client.get(
        f"/warehouse/queue?line_id={catalog['line_active_id']}", headers=_auth(client, "9001")
    ).json()
    assert "M1" not in {item["material_code"] for item in queue}


def test_scan_already_prepared_returns_409(client, seed_users, catalog):
    _create_request_as_tl(client, catalog, ["M1"])
    headers = _auth(client, "9001")
    first = client.post(
        "/warehouse/scan", json={"material_code": "M1", "storage_unit": "BIN-1"}, headers=headers
    )
    assert first.status_code == 200
    second = client.post(
        "/warehouse/scan", json={"material_code": "M1", "storage_unit": "BIN-2"}, headers=headers
    )
    assert second.status_code == 409


def test_scan_unknown_material_returns_404(client, seed_users, catalog):
    r = client.post(
        "/warehouse/scan",
        json={"material_code": "DOES-NOT-EXIST", "storage_unit": "B1"},
        headers=_auth(client, "9001"),
    )
    assert r.status_code == 404


# --- concurrency guard (real threads, file-backed SQLite) -------------------
def test_concurrent_scans_only_one_succeeds(tmp_path):
    """Two threads scan the same single SENT line at once; exactly one wins."""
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
            warehouse_service.scan_material(db, current, "RACE", "BIN-1")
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
