"""In-app spreadsheet upload endpoints (procurement + admin).

Procurement (and admin) upload the weekly plan and the LT10 stock export from the
browser — no terminal. Each upload is saved to a temp file, run through the shared
import logic (same code the CLI uses), then deleted. Imports are atomic: a bad file
imports nothing and returns a clear 400, and every attempt is recorded in the log.
"""

import os
import tempfile

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import get_db
from app.core.security import require_role
from app.models.users import User
from app.schemas.imports import (
    ImportLogRead,
    ImportResult,
    MaterialCatalogHealth,
    MaterialCatalogRebuildResult,
    PlanImportJob,
    PlanImportStatus,
)
from app.services import imports as imports_service

# Procurement/admin keep full import access. Logistics may update the live LT10
# snapshot and read the same audit history, but cannot alter plans or materials.
require_import = require_role("procurement", "admin")
require_stock_import = require_role("procurement", "admin", "logistics")

router = APIRouter(prefix="/imports", tags=["imports"])

_ALLOWED_SUFFIXES = (".xlsx", ".xls")


def _cleanup(path: str) -> None:
    """Best-effort delete of the temp upload — never mask the import's result."""
    try:
        os.unlink(path)
    except OSError:
        pass


def _save_upload(file: UploadFile) -> str:
    """Persist the upload to a temp .xlsx path (pandas/openpyxl read from disk)."""
    name = file.filename or "upload.xlsx"
    suffix = os.path.splitext(name)[1].lower()
    if suffix not in _ALLOWED_SUFFIXES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please upload an Excel file (.xlsx or .xls).",
        )
    fd, path = tempfile.mkstemp(suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(file.file.read())
    except Exception:
        _cleanup(path)
        raise
    return path


@router.post("/plan", response_model=PlanImportJob, status_code=status.HTTP_202_ACCEPTED)
def upload_plan(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    current_user: User = Depends(require_import),
    db: Session = Depends(get_db),
) -> PlanImportJob:
    """Accept the weekly plan Excel and import it in the background.

    A real plan (≈1900 rows / 35 lines) takes longer than the platform's request
    timeout, so we return 202 immediately with a ``job_id`` and run the import in
    a BackgroundTask. The client polls ``GET /imports/plan/status/{job_id}``.
    """
    path = _save_upload(file)
    source_file = file.filename or "upload.xlsx"
    job_id = imports_service.create_pending_import(
        db, import_type="plan", source_file=source_file, user_id=current_user.id
    )
    # The request session closes when this returns, so the job needs its own
    # session bound to the SAME engine (works for prod and the test DB override).
    # The background task owns the temp file from here and deletes it when done.
    session_factory = sessionmaker(
        bind=db.get_bind(), autoflush=False, expire_on_commit=False, class_=Session
    )
    background_tasks.add_task(
        imports_service.run_plan_import_job,
        session_factory,
        job_id,
        path,
        source_file,
        current_user.id,
    )
    return PlanImportJob(
        job_id=job_id,
        status="PENDING",
        message="Plan import queued and running in the background.",
    )


@router.get("/plan/status/{job_id}", response_model=PlanImportStatus)
def plan_import_status(
    job_id: int,
    current_user: User = Depends(require_import),
    db: Session = Depends(get_db),
) -> PlanImportStatus:
    """Poll a background plan import: PENDING while running, then OK or FAILED."""
    row = imports_service.get_plan_import_status(db, job_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Import job not found."
        )
    return PlanImportStatus(
        job_id=row.id,
        status=row.status,
        rows_loaded=row.rows_loaded,
        message=row.message,
        source_file=row.source_file,
    )


@router.post("/lt10", response_model=ImportResult)
def upload_lt10(
    file: UploadFile = File(...),
    current_user: User = Depends(require_stock_import),
    db: Session = Depends(get_db),
) -> ImportResult:
    """Upload the LT10 stock export — replaces the current stock snapshot."""
    path = _save_upload(file)
    try:
        return imports_service.run_lt10_import(
            db, path, file.filename or "upload.xlsx", current_user.id
        )
    finally:
        _cleanup(path)


@router.post("/lt10/trigger", response_model=PlanImportJob, status_code=status.HTTP_202_ACCEPTED)
def trigger_lt10_refresh(
    current_user: User = Depends(require_stock_import),
    db: Session = Depends(get_db),
) -> PlanImportJob:
    """Queue an LT10 refresh job; the automation worker or manual flow can poll it."""
    job_id = imports_service.create_pending_import(
        db, import_type="lt10", source_file="SAP LT10 refresh", user_id=current_user.id
    )
    return PlanImportJob(
        job_id=job_id,
        status="PENDING",
        message="LT10 refresh queued and waiting for the SAP automation worker.",
    )


@router.get("/lt10/status/{job_id}", response_model=PlanImportStatus)
def lt10_import_status(
    job_id: int,
    current_user: User = Depends(require_stock_import),
    db: Session = Depends(get_db),
) -> PlanImportStatus:
    """Poll a queued LT10 refresh: PENDING while the worker is running, then OK or FAILED."""
    row = imports_service.get_lt10_import_status(db, job_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="LT10 import job not found."
        )
    return PlanImportStatus(
        job_id=row.id,
        status=row.status,
        rows_loaded=row.rows_loaded,
        message=row.message,
        source_file=row.source_file,
    )


@router.post("/materials", response_model=ImportResult)
def upload_materials(
    file: UploadFile = File(...),
    current_user: User = Depends(require_import),
    db: Session = Depends(get_db),
) -> ImportResult:
    """Upload a materials-master Excel — upserts description/uom/material_type.

    Never deletes materials (they're referenced by FK from stock/bom/requests/
    scans/feed_history); blank cells in the file do not overwrite existing values.
    """
    path = _save_upload(file)
    try:
        return imports_service.run_materials_import(
            db, path, file.filename or "upload.xlsx", current_user.id
        )
    finally:
        _cleanup(path)


@router.get("/history", response_model=list[ImportLogRead])
def get_import_history(
    current_user: User = Depends(require_stock_import),
    db: Session = Depends(get_db),
) -> list[ImportLogRead]:
    """Recent plan + LT10 import attempts: file, when, by whom, OK/FAILED."""
    return imports_service.import_history(db)


@router.get("/material-catalog/health", response_model=MaterialCatalogHealth)
def get_material_catalog_health(
    current_user: User = Depends(require_import),
    db: Session = Depends(get_db),
) -> MaterialCatalogHealth:
    return imports_service.material_catalog_health(db)


@router.post("/material-catalog/rebuild", response_model=MaterialCatalogRebuildResult)
def rebuild_material_catalog(
    current_user: User = Depends(require_import),
    db: Session = Depends(get_db),
) -> MaterialCatalogRebuildResult:
    return imports_service.rebuild_material_catalog(db)
