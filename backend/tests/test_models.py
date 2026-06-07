"""Verify the models register the full schema on Base.metadata.

No database needed — this only inspects the in-memory metadata.
"""

import app.models  # noqa: F401  (registers models on Base.metadata)
from app.core.database import Base

EXPECTED_TABLES = {
    "users",
    "production_lines",
    "part_numbers",
    "materials",
    "bom",
    "stock",
    "requests",
    "request_lines",
    "stock_import_log",
}


def test_all_tables_registered() -> None:
    assert EXPECTED_TABLES <= set(Base.metadata.tables)


def test_request_line_status_defaults_to_sent() -> None:
    status = Base.metadata.tables["request_lines"].columns["status"]
    assert status.server_default is not None
    assert "SENT" in str(status.server_default.arg)


def test_quantity_check_constraint_present() -> None:
    constraints = Base.metadata.tables["request_lines"].constraints
    names = {c.name for c in constraints}
    assert "ck_request_lines_quantity_positive" in names
