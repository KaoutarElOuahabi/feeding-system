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


def login(client: TestClient, personnel_id: str, password: str):
    return client.post(
        "/auth/login", json={"personnel_id": personnel_id, "password": password}
    )


def access_token(client: TestClient, personnel_id: str) -> str:
    return login(client, personnel_id, TEST_PASSWORD).json()["access_token"]
