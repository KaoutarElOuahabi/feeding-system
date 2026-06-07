"""Seed one test user per role with Argon2 hashes.

This is a convenience script, NOT a migration — it inserts data, not schema.
Run it AFTER the tables exist (`alembic upgrade head`).

Usage (from the backend/ folder, with the venv active):

    python scripts/seed_users.py

Idempotent: existing personnel IDs are left untouched.
"""

import pathlib
import sys

# Make the app package importable when run as a plain script.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models.users import User
from sqlalchemy import select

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


def main() -> None:
    db = SessionLocal()
    created: list[dict] = []
    skipped: list[str] = []
    try:
        for spec in SEED_USERS:
            exists = db.scalar(
                select(User).where(User.personnel_id == spec["personnel_id"])
            )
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
        db.commit()
    finally:
        db.close()

    print("Seed complete.")
    if created:
        print("\nCreated users  (personnel_id / password / role):")
        for spec in created:
            print(f"  {spec['personnel_id']:>6}  {spec['password']:<14}  {spec['role']}")
    if skipped:
        print(f"\nAlready existed (unchanged): {', '.join(skipped)}")
    if not created and not skipped:
        print("Nothing to do.")


if __name__ == "__main__":
    main()
