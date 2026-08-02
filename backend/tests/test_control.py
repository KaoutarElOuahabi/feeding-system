"""Stage C — the control / freeze list (admin + procurement)."""

from datetime import UTC, datetime

from app.models.master_data import Bom, DailyPlan, PartNumber, ProductionLine
from app.models.requests import Request, RequestLine, RequestLineStatus
from app.models.users import User, UserLine
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.conftest import _TestingSession, access_token, plan_budget_day


def _auth(client: TestClient, personnel_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token(client, personnel_id)}"}


def _seed_week(catalog) -> None:
    """Plan M1 weekly=100 but request 120 (OVER); plan M2 weekly=50, request 50 (AT_LIMIT)."""
    db = _TestingSession()
    try:
        # An in-window day (Mon–Sat) so the weekly totals are 100/50 every day,
        # including Sundays (when bare `today` is outside the plan week).
        plan_day = plan_budget_day()
        line_id = catalog["line_active_id"]
        pn = catalog["part_number_id"]
        tl_id = db.scalar(select(User.id).where(User.personnel_id == "5260"))

        db.add_all(
            [
                DailyPlan(
                    plan_date=plan_day, production_line_id=line_id,
                    part_number_id=pn, material_code="M1", qty_needed_today=100,
                ),
                DailyPlan(
                    plan_date=plan_day, production_line_id=line_id,
                    part_number_id=pn, material_code="M2", qty_needed_today=50,
                ),
            ]
        )
        req = Request(
            production_line_id=line_id, part_number_id=pn, requested_by=tl_id,
            created_at=datetime.now(UTC).replace(tzinfo=None),
        )
        req.lines.append(RequestLine(material_code="M1", quantity=120, status=RequestLineStatus.SENT))
        req.lines.append(RequestLine(material_code="M2", quantity=50, status=RequestLineStatus.SENT))
        db.add(req)
        db.commit()
    finally:
        db.close()


def test_control_list_flags_over_and_at_limit(client, seed_users, catalog, make_user):
    make_user("7000", "procurement")
    _seed_week(catalog)

    rows = client.get("/control/materials", headers=_auth(client, "7000")).json()
    by_code = {r["material_code"]: r for r in rows}

    assert by_code["M1"]["flag"] == "OVER"
    assert by_code["M1"]["qty_weekly_used"] == 120.0
    assert by_code["M2"]["flag"] == "AT_LIMIT"
    assert by_code["M2"]["qty_weekly_remaining"] == 0.0


def test_freeze_then_unfreeze(client, seed_users, catalog):
    _seed_week(catalog)
    pn = catalog["part_number_id"]

    frozen = client.post(
        "/control/freeze",
        json={"part_number_id": pn, "material_code": "M1", "frozen": True, "comment": "Hold it"},
        headers=_auth(client, "1000"),
    )
    assert frozen.status_code == 200
    assert frozen.json()["frozen"] is True
    assert frozen.json()["qty_weekly_remaining"] == 0.0

    released = client.post(
        "/control/freeze",
        json={"part_number_id": pn, "material_code": "M1", "frozen": False},
        headers=_auth(client, "1000"),
    )
    assert released.status_code == 200
    assert released.json()["frozen"] is False


def test_freeze_blocks_team_leader_request(client, seed_users, catalog, make_user):
    """A frozen material can't be requested by a team leader (weekly remaining forced to 0)."""
    make_user("7000", "procurement")
    pn = catalog["part_number_id"]
    line_id = catalog["line_active_id"]

    # Give M1 weekly room so only the freeze can block it.
    db = _TestingSession()
    try:
        db.add(
            DailyPlan(
                plan_date=plan_budget_day(), production_line_id=line_id,
                part_number_id=pn, material_code="M1", qty_needed_today=100,
            )
        )
        tl_id = db.scalar(select(User.id).where(User.personnel_id == "5260"))
        db.add(UserLine(user_id=tl_id, line_id=line_id))
        db.commit()
    finally:
        db.close()

    client.post(
        "/control/freeze",
        json={"part_number_id": pn, "material_code": "M1", "frozen": True},
        headers=_auth(client, "7000"),
    )

    blocked = client.post(
        "/requests",
        json={
            "production_line_id": line_id,
            "part_number_id": pn,
            "lines": [{"material_code": "M1", "quantity": 5}],
        },
        headers=_auth(client, "5260"),
    )
    assert blocked.status_code == 400
    assert "frozen" in blocked.json()["detail"].lower()


def test_freeze_blocks_unplanned_request(client, seed_users, catalog):
    """Freeze is absolute: a frozen material blocks an UNPLANNED request too (V1 Step 7)."""
    pn = catalog["part_number_id"]
    line_id = catalog["line_active_id"]

    # Assign the team leader; add NO plan today -> any request for this PN is unplanned.
    db = _TestingSession()
    try:
        tl_id = db.scalar(select(User.id).where(User.personnel_id == "5260"))
        db.add(UserLine(user_id=tl_id, line_id=line_id))
        db.commit()
    finally:
        db.close()

    # Freeze M1 across every PN that uses it.
    client.post(
        "/control/material-freeze",
        json={"material_code": "M1", "frozen": True},
        headers=_auth(client, "1000"),
    )

    blocked = client.post(
        "/requests",
        json={
            "production_line_id": line_id,
            "part_number_id": pn,
            "lines": [{"material_code": "M1", "quantity": 5}],
        },
        headers=_auth(client, "5260"),
    )
    assert blocked.status_code == 400
    assert "frozen" in blocked.json()["detail"].lower()


def test_freeze_blocks_preparer_request(client, seed_users, catalog, make_user):
    """Preparer demand must also respect procurement freeze for the material."""
    make_user("8100", "preparer")

    client.post(
        "/control/material-freeze",
        json={"material_code": "M1", "frozen": True},
        headers=_auth(client, "1000"),
    )

    blocked = client.post(
        "/requests/preparation",
        json={
            "production_line_id": catalog["line_active_id"],
            "material_code": "M1",
            "quantity": 5,
        },
        headers=_auth(client, "8100"),
    )
    assert blocked.status_code == 400
    assert "frozen" in blocked.json()["detail"].lower()


def test_control_requires_admin_or_procurement(client, seed_users, catalog):
    assert client.get("/control/materials", headers=_auth(client, "5260")).status_code == 403
    assert client.get("/control/materials", headers=_auth(client, "9001")).status_code == 403


# --- V1 Step 7: freeze-by-material (procurement + admin) ---------------------
def _second_pn_using(material: str, line_name: str = "Line B") -> int:
    """Add a second line + PN whose BOM also uses `material`. Returns the PN id."""
    db = _TestingSession()
    try:
        line = ProductionLine(name=line_name, is_active=True)
        db.add(line)
        db.flush()
        pn = PartNumber(part_number=f"PN-{line_name}", production_line_id=line.id)
        db.add(pn)
        db.flush()
        db.add(Bom(part_number_id=pn.id, material_code=material, qty_per_unit=1))
        db.commit()
        return pn.id
    finally:
        db.close()


def test_material_search_finds_bom_materials(client, seed_users, catalog, make_user):
    make_user("8000", "procurement")  # procurement owns freeze-by-material
    rows = client.get("/control/material-search?q=M1", headers=_auth(client, "8000")).json()
    assert any(r["material_code"] == "M1" for r in rows)


def test_material_usage_lists_every_line_and_pn(client, seed_users, catalog):
    other_pn = _second_pn_using("M1")
    r = client.get("/control/material-usage?material_code=M1", headers=_auth(client, "1000"))
    body = r.json()
    assert body["material_code"] == "M1"
    pn_ids = {u["part_number_id"] for u in body["usage"]}
    assert {catalog["part_number_id"], other_pn} <= pn_ids
    assert all(u["frozen"] is False for u in body["usage"])  # nothing frozen yet


def test_freeze_material_everywhere_then_unfreeze(client, seed_users, catalog):
    other_pn = _second_pn_using("M1")

    frozen = client.post(
        "/control/material-freeze",
        json={"material_code": "M1", "frozen": True, "comment": "Shortage"},
        headers=_auth(client, "1000"),
    )
    assert frozen.status_code == 200, frozen.text
    by_pn = {u["part_number_id"]: u for u in frozen.json()["usage"]}
    assert by_pn[catalog["part_number_id"]]["frozen"] is True
    assert by_pn[other_pn]["frozen"] is True  # frozen on EVERY PN that uses it

    released = client.post(
        "/control/material-freeze",
        json={"material_code": "M1", "frozen": False},
        headers=_auth(client, "1000"),
    )
    assert all(u["frozen"] is False for u in released.json()["usage"])


def test_freeze_material_specific_pn_only(client, seed_users, catalog):
    other_pn = _second_pn_using("M1")
    target = catalog["part_number_id"]

    body = client.post(
        "/control/material-freeze",
        json={"material_code": "M1", "frozen": True, "part_number_id": target},
        headers=_auth(client, "1000"),
    ).json()
    by_pn = {u["part_number_id"]: u for u in body["usage"]}
    assert by_pn[target]["frozen"] is True
    assert by_pn[other_pn]["frozen"] is False  # the other PN is untouched


def test_freeze_material_rejects_pn_not_using_material(client, seed_users, catalog):
    # PN-1 uses M1/M2, not a made-up code; ask to freeze a material it doesn't use.
    r = client.post(
        "/control/material-freeze",
        json={"material_code": "M2", "frozen": True, "part_number_id": _second_pn_using("M1")},
        headers=_auth(client, "1000"),
    )
    assert r.status_code == 400


def test_freeze_by_material_procurement_allowed_team_leader_forbidden(
    client, seed_users, catalog, make_user
):
    make_user("8000", "procurement")
    url = "/control/material-usage?material_code=M1"
    assert client.get(url, headers=_auth(client, "8000")).status_code == 200
    # Team leader / logistics may not use the freeze-by-material endpoints.
    assert client.get(url, headers=_auth(client, "5260")).status_code == 403
