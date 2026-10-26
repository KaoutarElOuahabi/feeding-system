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
    status: str | None  # PENDING | OK | FAILED
    message: str | None
    imported_by_name: str | None
    imported_at: datetime


class PlanImportJob(BaseModel):
    """202 response: the plan upload was accepted and is importing in the background."""

    job_id: int
    status: str  # "PENDING"
    message: str | None = None


class PlanImportStatus(BaseModel):
    """Poll response for a background plan import (GET /imports/plan/status/{job_id})."""

    job_id: int
    status: str | None  # PENDING | OK | FAILED
    rows_loaded: int | None
    message: str | None
    source_file: str | None


class MaterialCatalogHealth(BaseModel):
    total_materials: int
    missing_descriptions: int
    missing_uom: int
    references_in_operations: int
    missing_in_catalog: int
    last_import_at: datetime | None


class MaterialCatalogRebuildResult(BaseModel):
    created: int
    updated_from_history: int
    total_references_seen: int
