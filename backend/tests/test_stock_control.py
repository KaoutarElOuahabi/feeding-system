"""Stock Control (admin): block a material, cap its weekly quantity, lift it."""

from datetime import UTC, datetime

from app.models.master_data import Bom, DailyPlan, PartNumber, ProductionLine
from app.models.requests import RequestLine, RequestLineStatus
from app.models.users import User, UserLine
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.conftest import _TestingSession, access_token, plan_budget_day


def _auth(client: TestClient, personnel_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token(client, personnel_id)}"}


def _plan_and_assign(catalog, material="M1", qty=100) -> None:
    """Give M1 weekly budget on the catalog PN and assign the team leader to the line."""
    db = _TestingSession()
    try:
        db.add(
            DailyPlan(
                plan_date=plan_budget_day(),
                production_line_id=catalog["line_active_id"],
                part_number_id=catalog["part_number_id"],
                material_code=material,
                qty_needed_today=qty,
            )
        )
        tl_id = db.scalar(select(User.id).where(User.personnel_id == "5260"))
        db.add(UserLine(user_id=tl_id, line_id=catalog["line_active_id"]))
        db.commit()
    finally:
        db.close()


def test_block_lists_restriction_and_blocks_request(client, seed_users, catalog):
    _plan_and_assign(catalog)
    pn = catalog["part_number_id"]
    line = catalog["line_active_id"]

    r = client.post(
        "/stock-control/restrictions",
        json={"material_code": "M1", "part_number_id": pn, "restriction_type": "BLOCK"},
        headers=_auth(client, "1000"),
    )
    assert r.status_code == 200, r.text
    rows = r.json()
    m1 = next(row for row in rows if row["material_code"] == "M1")
    assert m1["restriction_type"] == "BLOCK"

    blocked = client.post(
        "/requests",
        json={
            "production_line_id": line,
            "part_number_id": pn,
            "lines": [{"material_code": "M1", "quantity": 5}],
        },
        headers=_auth(client, "5260"),
    )
    assert blocked.status_code == 400
    assert "frozen" in blocked.json()["detail"].lower()

    # The team-leader material list reports the blocked state.
    mats = client.get(
        f"/part-numbers/{pn}/materials", headers=_auth(client, "5260")
    ).json()
    assert next(m for m in mats if m["material_code"] == "M1")["frozen"] is True


def test_cap_limits_weekly_quantity(client, seed_users, catalog):
    _plan_and_assign(catalog, qty=100)
    pn = catalog["part_number_id"]
    line = catalog["line_active_id"]

    # Cap M1 at 10/week (plan total is 100).
    r = client.post(
        "/stock-control/restrictions",
        json={
            "material_code": "M1",
            "part_number_id": pn,
            "restriction_type": "CAP",
            "cap_qty": 10,
        },
        headers=_auth(client, "1000"),
    )
    assert r.status_code == 200, r.text
    m1 = next(row for row in r.json() if row["material_code"] == "M1")
    assert m1["restriction_type"] == "CAP"
    assert m1["cap_qty"] == 10.0

    mats = client.get(
        f"/part-numbers/{pn}/materials", headers=_auth(client, "5260")
    ).json()
    m1_plan = next(m for m in mats if m["material_code"] == "M1")
    assert m1_plan["cap_qty"] == 10.0
    assert m1_plan["qty_weekly_remaining"] == 10.0  # capped, nothing used yet

    # Fed-based cap: requests can queue above cap until feed consumes it.
    ok = client.post(
        "/requests",
        json={
            "production_line_id": line,
            "part_number_id": pn,
            "lines": [{"material_code": "M1", "quantity": 8}],
        },
        headers=_auth(client, "5260"),
    )
    assert ok.status_code == 201, ok.text

    too_much = client.post(
        "/requests",
        json={
            "production_line_id": line,
            "part_number_id": pn,
            "lines": [{"material_code": "M1", "quantity": 5}],  # queued > cap is allowed until fed
        },
        headers=_auth(client, "5260"),
    )
    assert too_much.status_code == 201, too_much.text


def test_remove_restriction_lifts_it(client, seed_users, catalog):
    _plan_and_assign(catalog)
    pn = catalog["part_number_id"]

    client.post(
        "/stock-control/restrictions",
        json={"material_code": "M1", "part_number_id": pn, "restriction_type": "BLOCK"},
        headers=_auth(client, "1000"),
    )
    removed = client.post(
        "/stock-control/restrictions/remove",
        json={"material_code": "M1", "part_number_id": pn},
        headers=_auth(client, "1000"),
    )
    assert removed.status_code == 200
    assert removed.json() == []  # no active restrictions left


def test_block_all_pns_collapses_to_all(client, seed_users, catalog):
    # Add a second PN that also uses M1, then block M1 across all PNs.
    db = _TestingSession()
    try:
        line = ProductionLine(name="Line B", is_active=True)
        db.add(line)
        db.flush()
        pn2 = PartNumber(part_number="PN-B", production_line_id=line.id)
        db.add(pn2)
        db.flush()
        db.add(Bom(part_number_id=pn2.id, material_code="M1", qty_per_unit=1))
        db.commit()
    finally:
        db.close()

    r = client.post(
        "/stock-control/restrictions",
        json={"material_code": "M1", "restriction_type": "BLOCK"},
        headers=_auth(client, "1000"),
    )
    assert r.status_code == 200, r.text
    m1_rows = [row for row in r.json() if row["material_code"] == "M1"]
    assert len(m1_rows) == 1
    assert m1_rows[0]["part_number_id"] is None
    assert m1_rows[0]["scope_label"] == "All PNs"


def test_all_pns_cap_is_shared_across_preparation_and_tl_by_fed(client, seed_users, catalog, make_user):
    _plan_and_assign(catalog, qty=100)
    make_user("7001", "preparer")

    # CAP 10 for all PNs using M1.
    cap = client.post(
        "/stock-control/restrictions",
        json={"material_code": "M1", "restriction_type": "CAP", "cap_qty": 10},
        headers=_auth(client, "1000"),
    )
    assert cap.status_code == 200, cap.text

    # Preparer sends demand 6 (requesting is allowed regardless of cap until fed).
    prep = client.post(
        "/requests/preparation",
        json={
            "production_line_id": catalog["line_active_id"],
            "material_code": "M1",
            "quantity": 6,
        },
        headers=_auth(client, "7001"),
    )
    assert prep.status_code == 201, prep.text
    prep_line_id = prep.json()["lines"][0]["id"]

    # Simulate warehouse-fed quantity on that preparation line.
    db = _TestingSession()
    try:
        line = db.get(RequestLine, prep_line_id)
        assert line is not None
        line.qty_fed = 6
        line.status = RequestLineStatus.DONE
        db.commit()
    finally:
        db.close()

    # Team leader can request only remaining 4 from global cap 10.
    over = client.post(
        "/requests",
        json={
            "production_line_id": catalog["line_active_id"],
            "part_number_id": catalog["part_number_id"],
            "lines": [{"material_code": "M1", "quantity": 5}],
        },
        headers=_auth(client, "5260"),
    )
    assert over.status_code == 400
    assert "fed-based weekly cap" in over.json()["detail"]


def test_stock_control_admin_only(client, seed_users, catalog, make_user):
    make_user("7000", "procurement")
    assert client.get("/stock-control/restrictions", headers=_auth(client, "5260")).status_code == 403
    assert client.get("/stock-control/restrictions", headers=_auth(client, "7000")).status_code == 200
    assert client.get("/stock-control/restrictions", headers=_auth(client, "1000")).status_code == 200
