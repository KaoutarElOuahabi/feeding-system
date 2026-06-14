"""Warehouse/logistics endpoints (logistics role only)."""

from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_role
from app.models.users import User
from app.schemas.requests import RequestLineRead
from app.schemas.warehouse import (
    FeedHistoryRow,
    HistoryItem,
    ManualBoxRequest,
    ScanEditRequest,
    ScanRecord,
    ScanRequest,
    ScanResult,
    StockBox,
    UndoResult,
    WarehouseQueueItem,
)
from app.services import warehouse as warehouse_service

require_logistics = require_role("logistics")
# Reading the queue is also allowed for procurement/admin so they can see and act
# on the Unplanned tab (approve/reject). Feeding (scan/manual/done) stays logistics.
require_queue_read = require_role("logistics", "procurement", "admin")

router = APIRouter(prefix="/warehouse", tags=["warehouse"])


@router.get("/queue", response_model=list[WarehouseQueueItem])
def get_queue(
    line_id: int | None = None,
    status: str = "OPEN",  # one of the line statuses, or "OPEN" = SENT + IN_PROGRESS
    planned: bool | None = None,  # True = planned board, False = Unplanned view, None = both
    current_user: User = Depends(require_queue_read),
    db: Session = Depends(get_db),
) -> list[WarehouseQueueItem]:
    return warehouse_service.get_queue(db, line_id, status, planned)


@router.get("/history", response_model=list[HistoryItem])
def get_history(
    day: date | None = None,
    line_id: int | None = None,
    result: str | None = None,  # "ON_TIME" | "LATE" to filter, else all
    current_user: User = Depends(require_logistics),
    db: Session = Depends(get_db),
) -> list[HistoryItem]:
    """Read-only feeding history for a day: who requested, who fed, when, on-time."""
    return warehouse_service.get_history(db, day, line_id, result)


@router.get("/feed-history", response_model=list[FeedHistoryRow])
def get_feed_history(
    day: date | None = None,
    line_id: int | None = None,
    material: str | None = None,
    current_user: User = Depends(require_logistics),
    db: Session = Depends(get_db),
) -> list[FeedHistoryRow]:
    """Permanent frozen feed record (written on Mark done), newest first.

    Separate from live stock and never altered by LT10/plan re-imports.
    """
    return warehouse_service.list_feed_history(db, day, line_id, material)


@router.post("/scan", response_model=ScanResult)
def scan(
    payload: ScanRequest,
    current_user: User = Depends(require_logistics),
    db: Session = Depends(get_db),
) -> ScanResult:
    """Scan one HU box — material/qty/bin are read from stock by HU."""
    return warehouse_service.scan_hu(
        db, current_user, payload.hu, payload.qty, payload.line_id
    )


@router.post(
    "/request-lines/{request_line_id}/manual-box", response_model=ScanResult
)
def add_manual_box(
    request_line_id: int,
    payload: ManualBoxRequest,
    current_user: User = Depends(require_logistics),
    db: Session = Depends(get_db),
) -> ScanResult:
    """Feed a manually-entered box (HU + qty) for stock not in the FIFO list.

    Same over-feed guard as a normal scan — capped to the line's remaining need.
    """
    return warehouse_service.add_manual_box(
        db, current_user, request_line_id, payload.hu, payload.qty
    )


@router.get(
    "/request-lines/{request_line_id}/scans", response_model=list[ScanRecord]
)
def list_scans(
    request_line_id: int,
    current_user: User = Depends(require_logistics),
    db: Session = Depends(get_db),
) -> list[ScanRecord]:
    return warehouse_service.list_scans(db, request_line_id)


@router.get(
    "/request-lines/{request_line_id}/boxes", response_model=list[StockBox]
)
def list_boxes(
    request_line_id: int,
    current_user: User = Depends(require_logistics),
    db: Session = Depends(get_db),
) -> list[StockBox]:
    """Available HU boxes for this line's material, FIFO-ordered (oldest batch first)."""
    return warehouse_service.list_boxes(db, request_line_id)


@router.patch(
    "/request-lines/{request_line_id}/done", response_model=RequestLineRead
)
def mark_done(
    request_line_id: int,
    current_user: User = Depends(require_logistics),
    db: Session = Depends(get_db),
) -> RequestLineRead:
    """Close a request line — the warehouse decides it has fed enough."""
    return warehouse_service.mark_done(db, current_user, request_line_id)


@router.post("/scans/{scan_id}/undo", response_model=UndoResult)
def undo_scan(
    scan_id: int,
    current_user: User = Depends(require_logistics),
    db: Session = Depends(get_db),
) -> UndoResult:
    """Remove/undo a scan: restore stock, subtract from qty_fed (never hard-deleted)."""
    return warehouse_service.undo_scan(db, current_user, scan_id)


@router.patch("/scans/{scan_id}", response_model=ScanResult)
def edit_scan(
    scan_id: int,
    payload: ScanEditRequest,
    current_user: User = Depends(require_logistics),
    db: Session = Depends(get_db),
) -> ScanResult:
    """Correct a scan's quantity in place — adjusts stock by the delta, logs who/when."""
    return warehouse_service.edit_scan(db, current_user, scan_id, payload.qty)
