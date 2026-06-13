"""In-app spreadsheet upload endpoints (planner + admin).

The planner (and admin) upload the weekly plan and the LT10 stock export from the
browser — no terminal. Each upload is saved to a temp file, run through the shared
import logic (same code the CLI uses), then deleted. Imports are atomic: a bad file
imports nothing and returns a clear 400, and every attempt is recorded in the log.
"""

import os
import tempfile

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_role
from app.models.users import User
from app.schemas.imports import ImportLogRead, ImportResult
from app.services import imports as imports_service

# The feeding person (planner) loads the new week; admin can do it too.
require_import = require_role("planner", "admin")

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


@router.post("/plan", response_model=ImportResult)
def upload_plan(
    file: UploadFile = File(...),
    current_user: User = Depends(require_import),
    db: Session = Depends(get_db),
) -> ImportResult:
    """Upload the weekly plan Excel (ROH Planning sheet)."""
    path = _save_upload(file)
    try:
        return imports_service.run_plan_import(
            db, path, file.filename or "upload.xlsx", current_user.id
        )
    finally:
        _cleanup(path)


@router.post("/lt10", response_model=ImportResult)
def upload_lt10(
    file: UploadFile = File(...),
    current_user: User = Depends(require_import),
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


@router.get("/history", response_model=list[ImportLogRead])
def get_import_history(
    current_user: User = Depends(require_import),
    db: Session = Depends(get_db),
) -> list[ImportLogRead]:
    """Recent plan + LT10 import attempts: file, when, by whom, OK/FAILED."""
    return imports_service.import_history(db)
