"""Stock Control (admin): block a material, cap its weekly quantity, lift it."""

from datetime import UTC, datetime

from app.models.master_data import Bom, DailyPlan, PartNumber, ProductionLine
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

    # Requesting within the cap works; beyond it is rejected.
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
            "lines": [{"material_code": "M1", "quantity": 5}],  # 8 + 5 > cap 10
        },
        headers=_auth(client, "5260"),
    )
    assert too_much.status_code == 400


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


def test_stock_control_admin_only(client, seed_users, catalog, make_user):
    make_user("7000", "procurement")
    assert client.get("/stock-control/restrictions", headers=_auth(client, "5260")).status_code == 403
    assert client.get("/stock-control/restrictions", headers=_auth(client, "7000")).status_code == 403
    assert client.get("/stock-control/restrictions", headers=_auth(client, "1000")).status_code == 200
