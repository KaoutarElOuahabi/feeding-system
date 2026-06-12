"""Schemas for the in-app file import (weekly plan + LT10 stock)."""

from datetime import datetime

from pydantic import BaseModel


class ImportResult(BaseModel):
    """Outcome of one successful import, with a human-readable summary."""

    import_type: str  # 'plan' | 'lt10'
    source_file: str
    status: str  # "OK"
    rows_loaded: int
    message: str


class ImportLogRead(BaseModel):
    """One row of the import history."""

    id: int
    import_type: str | None
    source_file: str | None
    rows_loaded: int | None
    status: str | None  # OK | FAILED
    message: str | None
    imported_by_name: str | None
    imported_at: datetime
