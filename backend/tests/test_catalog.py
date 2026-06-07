"""Phase 4 read endpoints: production-lines, part-numbers, materials."""

from fastapi.testclient import TestClient

from tests.conftest import access_token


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
