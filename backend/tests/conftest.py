"""Shared test fixtures.

Uses a dedicated in-memory SQLite database (StaticPool keeps it alive across
connections) so tests never touch the real feeding.db. The app's get_db
dependency is overridden to use it, and the rate limiter is disabled to keep
tests deterministic.
"""

import app.models  # noqa: F401  (registers models on Base.metadata)
import pytest
from app.core.database import Base, get_db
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
