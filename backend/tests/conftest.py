"""Shared test fixtures.

Uses a dedicated in-memory SQLite database (StaticPool keeps it alive across
connections) so tests never touch the real feeding.db. The app's get_db
dependency is overridden to use it, and the rate limiter is disabled to keep
tests deterministic.
"""

from datetime import UTC, date, datetime, timedelta

import app.models  # noqa: F401  (registers models on Base.metadata)
import pytest
from app.core.database import Base, get_db
from app.core.dates import week_start
from app.core.security import hash_password, require_role
from app.main import app
from app.models.master_data import Bom, Material, PartNumber, ProductionLine
from app.models.stock import Stock
from app.models.users import User
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

TEST_PASSWORD = "Test1234!"


# --- Week-aware plan seeding (kills the Sunday date-flake) -------------------
# The production plan week is Mon–Sat (Sunday is outside ``plan_week_range``). So
# seeding a daily plan only for ``today`` gives the weekly gate nothing on a Sunday,
# which used to make every planned-request test fail when the suite ran on a Sunday.
# These helpers anchor plan seeding to the current ISO week instead of the bare
# ``today``, so tests pass on every day of the week.
def plan_budget_day(today: date | None = None) -> date:
    """A day guaranteed inside the Mon–Sat plan week (where weekly budget is summed).

    Equal to ``today`` on Mon–Sat, and the current ISO week's Saturday on Sunday
    (when ``today`` falls outside the plan window). Seeding a plan here gives the
    weekly gate budget every day, and — because it coincides with ``today`` Mon–Sat —
    leaves per-day weekly totals identical to the old ``today``-based seeds.
    """
    today = today or datetime.now(UTC).date()
    return today if today.weekday() < 6 else week_start(today) + timedelta(days=5)


def plan_seed_dates(today: date | None = None) -> list[date]:
    """Dates to seed a PN's daily plan on so a request is BOTH planned-today
    (``is_planned``) and has weekly budget.

    Mon–Sat: just ``today``. Sunday: ``today`` (so the is_planned check still sees a
    plan for the real today) plus the week's Saturday (so the weekly window has the
    budget). The extra Sunday row never inflates weekly totals — Sunday is outside the
    Mon–Sat sum — so weekly figures match the old ``today`` seeds exactly.
    """
    today = today or datetime.now(UTC).date()
    return sorted({today, plan_budget_day(today)})

_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestingSession = sessionmaker(
    bind=_engine, autoflush=False, expire_on_commit=False, class_=Session
)


def _override_get_db():
    db = _TestingSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = _override_get_db

# Disable rate limiting so repeated logins across tests don't hit the limit.
app.state.limiter.enabled = False

# Test-only routes to exercise require_role over real HTTP (token -> role check).
app.add_api_route(
    "/_test/admin-only",
    lambda: {"ok": True},
    methods=["GET"],
    dependencies=[Depends(require_role("admin"))],
)
app.add_api_route(
    "/_test/logistics-only",
    lambda: {"ok": True},
    methods=["GET"],
    dependencies=[Depends(require_role("logistics"))],
)

# These test-only routes are registered after create_app(), so they land AFTER the
# SPA catch-all ("/{full_path:path}") when the frontend is built. Push the catch-all
# back to the end so the specific routes above still match first (as in production,
# where every real route is registered before the catch-all).
app.router.routes.sort(key=lambda r: getattr(r, "path", "") == "/{full_path:path}")


@pytest.fixture(autouse=True)
def _fresh_schema():
    """Recreate empty tables before every test for isolation."""
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture
def seed_users() -> dict[str, str]:
    """Create one user per role; returns {role: personnel_id}."""
    rows = [
        ("5260", "Team Leader", "team_leader"),
        ("9001", "Logistics", "logistics"),
        ("1000", "Admin", "admin"),
    ]
    db = _TestingSession()
    try:
        for pid, name, role in rows:
            db.add(
                User(
                    personnel_id=pid,
                    full_name=name,
                    role=role,
                    password_hash=hash_password(TEST_PASSWORD),
                )
            )
        db.commit()
    finally:
        db.close()
    return {role: pid for pid, _name, role in rows}


@pytest.fixture
def catalog() -> dict[str, int]:
    """Insert a small known catalog; returns ids for assertions.

    - one active line ("Line A") with one part number ("PN-1")
    - one inactive line ("Line Z") with no part numbers
    - material M1 with two HU stock boxes (HU-A01=10 + HU-A02=5 -> 15), M2 none
    - BOM: PN-1 -> M1 (qty 2), M2 (qty 3)
    """
    db = _TestingSession()
    try:
        line_a = ProductionLine(name="Line A", is_active=True)
        line_z = ProductionLine(name="Line Z", is_active=False)
        db.add_all([line_a, line_z])
        db.flush()

        part = PartNumber(
            part_number="PN-1", production_line_id=line_a.id, description="Test part"
        )
        db.add(part)
        db.flush()

        db.add_all(
            [
                Material(material_code="M1", description="Material one"),
                Material(material_code="M2", description="Material two (no stock)"),
            ]
        )
        db.add_all(
            [
                Bom(part_number_id=part.id, material_code="M1", qty_per_unit=2),
                Bom(part_number_id=part.id, material_code="M2", qty_per_unit=3),
            ]
        )
        # Per-HU boxes so the warehouse can scan by HU. Batches set up a small FIFO
        # case (INV- feeds before the numeric batch).
        db.add_all(
            [
                Stock(
                    material_code="M1", storage_type="211", storage_bin="A-01",
                    hu="HU-A01", batch="0000000010", quantity=10,
                ),
                Stock(
                    material_code="M1", storage_type="211", storage_bin="A-02",
                    hu="HU-A02", batch="INV-0001", quantity=5,
                ),
            ]
        )
        db.commit()
        return {
            "line_active_id": line_a.id,
            "line_inactive_id": line_z.id,
            "part_number_id": part.id,
        }
    finally:
        db.close()


@pytest.fixture
def make_user():
    """Factory to create an extra user; returns the personnel_id."""

    def _make(personnel_id: str, role: str, password: str = TEST_PASSWORD) -> str:
        db = _TestingSession()
        try:
            db.add(
                User(
                    personnel_id=personnel_id,
                    full_name=f"User {personnel_id}",
                    role=role,
                    password_hash=hash_password(password),
                )
            )
            db.commit()
        finally:
            db.close()
        return personnel_id

    return _make


def login(client: TestClient, personnel_id: str, password: str):
    return client.post(
        "/auth/login", json={"personnel_id": personnel_id, "password": password}
    )


def access_token(client: TestClient, personnel_id: str) -> str:
    return login(client, personnel_id, TEST_PASSWORD).json()["access_token"]
