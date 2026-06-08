"""Seed test data: one user per role + a sample catalog
(production lines, part numbers, BOM rows, and stock).

This is a convenience script, NOT a migration — it inserts data, not schema.
Run it AFTER the tables exist (`alembic upgrade head`).

Usage (from the backend/ folder, with the venv active):

    python scripts/seed_users.py

Idempotent: rows are matched by their natural keys and left untouched if present.
"""

import pathlib
import sys
from datetime import UTC, datetime

# Make the app package importable when run as a plain script.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models.master_data import Bom, DailyPlan, Material, PartNumber, ProductionLine
from app.models.stock import Stock
from app.models.users import User
from sqlalchemy import select
from sqlalchemy.orm import Session

SEED_USERS = [
    {
        "personnel_id": "5260",
        "full_name": "Test Team Leader",
        "role": "team_leader",
        "password": "TeamLeader#1",
    },
    {
        "personnel_id": "9001",
        "full_name": "Test Logistics",
        "role": "logistics",
        "password": "Logistics#1",
    },
    {
        "personnel_id": "1000",
        "full_name": "Test Admin",
        "role": "admin",
        "password": "Admin#1",
    },
]

PRODUCTION_LINES = ["Antolin Sun-Visor", "Audi DS"]

MATERIALS = [
    ("50025804", "Spring clip"),
    ("10005307", "Wire harness 0.5m"),
    ("10005308", "Connector housing"),
    ("50025900", "Foam pad"),
    ("10006001", "Screw M4"),
]

# part_number -> (line_name, description, [(material_code, qty_per_unit), ...])
PART_NUMBERS = {
    "Z165053670": (
        "Antolin Sun-Visor",
        "Sun visor assembly LH",
        [("50025804", 2), ("10005307", 1), ("50025900", 1)],
    ),
    "Z165053671": (
        "Antolin Sun-Visor",
        "Sun visor assembly RH",
        [("50025804", 2), ("10005308", 1)],
    ),
    "A4D8800100": (
        "Audi DS",
        "Door switch panel",
        [("10005307", 1), ("10006001", 4)],
    ),
}

# material_code -> [(storage_type, storage_bin, quantity), ...]
# Note: 10006001 has no stock on purpose, so the materials endpoint shows 0.
STOCK = {
    "50025804": [("211", "A-01", 500), ("211", "A-02", 250)],
    "10005307": [("211", "B-10", 1200)],
    "10005308": [("211", "B-11", 80)],
    "50025900": [("981", "AUDIT-1", 40)],
}

# Today's plan: (line_name, material_code, qty_needed_today).
# 50025900 is seeded at 0 on purpose so the "Daily limit reached" state is
# visible out of the box (nothing more may be requested for it today).
DAILY_PLAN = [
    ("Antolin Sun-Visor", "50025804", 200),
    ("Antolin Sun-Visor", "10005307", 120),
    ("Antolin Sun-Visor", "10005308", 80),
    ("Antolin Sun-Visor", "50025900", 0),
    ("Audi DS", "10005307", 60),
    ("Audi DS", "10006001", 240),
]


def _get_or_create(db: Session, model, defaults: dict | None = None, **filters):
    obj = db.scalar(select(model).filter_by(**filters))
    if obj is not None:
        return obj, False
    obj = model(**{**filters, **(defaults or {})})
    db.add(obj)
    db.flush()  # assign PK so dependent rows can reference it
    return obj, True


def seed_users(db: Session) -> tuple[list[dict], list[str]]:
    created: list[dict] = []
    skipped: list[str] = []
    for spec in SEED_USERS:
        exists = db.scalar(select(User).where(User.personnel_id == spec["personnel_id"]))
        if exists is not None:
            skipped.append(spec["personnel_id"])
            continue
        db.add(
            User(
                personnel_id=spec["personnel_id"],
                full_name=spec["full_name"],
                role=spec["role"],
                password_hash=hash_password(spec["password"]),
            )
        )
        created.append(spec)
    return created, skipped


def seed_catalog(db: Session) -> dict[str, int]:
    counts = {
        "lines": 0,
        "materials": 0,
        "part_numbers": 0,
        "bom": 0,
        "stock": 0,
        "daily_plan": 0,
    }

    lines: dict[str, ProductionLine] = {}
    for name in PRODUCTION_LINES:
        line, created = _get_or_create(
            db, ProductionLine, name=name, defaults={"is_active": True}
        )
        lines[name] = line
        counts["lines"] += int(created)

    for code, desc in MATERIALS:
        _, created = _get_or_create(
            db, Material, material_code=code, defaults={"description": desc}
        )
        counts["materials"] += int(created)

    for pn_code, (line_name, desc, bom_rows) in PART_NUMBERS.items():
        part, created = _get_or_create(
            db,
            PartNumber,
            part_number=pn_code,
            production_line_id=lines[line_name].id,
            defaults={"description": desc},
        )
        counts["part_numbers"] += int(created)
        for material_code, qty in bom_rows:
            _, bom_created = _get_or_create(
                db,
                Bom,
                part_number_id=part.id,
                material_code=material_code,
                defaults={"qty_per_unit": qty},
            )
            counts["bom"] += int(bom_created)

    for material_code, rows in STOCK.items():
        for storage_type, storage_bin, qty in rows:
            _, created = _get_or_create(
                db,
                Stock,
                material_code=material_code,
                storage_type=storage_type,
                storage_bin=storage_bin,
                defaults={"quantity": qty},
            )
            counts["stock"] += int(created)

    # Today's plan (UTC day, matching how request timestamps are stored).
    today = datetime.now(UTC).date()
    for line_name, material_code, qty_needed in DAILY_PLAN:
        _, created = _get_or_create(
            db,
            DailyPlan,
            plan_date=today,
            production_line_id=lines[line_name].id,
            material_code=material_code,
            defaults={"qty_needed_today": qty_needed},
        )
        counts["daily_plan"] += int(created)

    return counts


def main() -> None:
    db = SessionLocal()
    try:
        created_users, skipped_users = seed_users(db)
        catalog_counts = seed_catalog(db)
        db.commit()
    finally:
        db.close()

    print("Seed complete.")
    if created_users:
        print("\nCreated users  (personnel_id / password / role):")
        for spec in created_users:
            print(f"  {spec['personnel_id']:>6}  {spec['password']:<14}  {spec['role']}")
    if skipped_users:
        print(f"\nUsers already existed (unchanged): {', '.join(skipped_users)}")

    print("\nCatalog rows created this run:")
    for key, count in catalog_counts.items():
        print(f"  {key:<13} {count}")


if __name__ == "__main__":
    main()
