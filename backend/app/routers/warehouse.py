"""Warehouse/logistics endpoints (with procurement gates where needed)."""

from datetime import date
from io import BytesIO

import pandas as pd
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_role
from app.models.users import User
from app.schemas.requests import RequestLineRead
from app.schemas.warehouse import (
    FeedHistoryRow,
    HistoryItem,
    ManualBoxRequest,
    MaterialKpiRead,
    NoStockHistoryItem,
    NoStockMarkRequest,
    UnplannedApproveRequest,
    ReturnRejectRequest,
    ScanEditRequest,
    ScanRecord,
    ScanRequest,
    ScanResult,
    StockBox,
    UnplannedApprovalItem,
    UndoResult,
    WarehouseQueueItem,
)
from app.services import warehouse as warehouse_service

require_logistics = require_role("logistics")
# Reading the queue is also allowed for procurement/admin so they can see and act
# on the Unplanned tab (approve/reject). Feeding (scan/done) stays logistics.
require_queue_read = require_role("logistics", "procurement", "admin")
require_procurement_or_admin = require_role("procurement", "admin")
require_logistics_or_admin = require_role("logistics", "admin")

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


@router.get("/material-kpi", response_model=MaterialKpiRead)
def get_material_kpi(
    material_code: str,
    line_id: int,
    part_number_id: int | None = None,
    current_user: User = Depends(require_logistics),
    db: Session = Depends(get_db),
) -> MaterialKpiRead:
    return warehouse_service.get_material_kpi(
        db,
        material_code,
        line_id,
        part_number_id=part_number_id,
    )


@router.get("/returns", response_model=list[WarehouseQueueItem])
def get_return_lines(
    status: str = "PENDING",  # PENDING | HISTORY | ALL
    current_user: User = Depends(require_logistics_or_admin),
    db: Session = Depends(get_db),
) -> list[WarehouseQueueItem]:
    return warehouse_service.get_return_lines(db, status)


@router.get("/requests/pending", response_model=list[UnplannedApprovalItem])
def list_pending_unplanned_requests(
    current_user: User = Depends(require_role("procurement", "admin")),
    db: Session = Depends(get_db),
) -> list[UnplannedApprovalItem]:
    return warehouse_service.list_pending_unplanned_requests(db)


@router.get("/history", response_model=list[HistoryItem])
def get_history(
    day: date | None = None,
    day_from: date | None = None,
    day_to: date | None = None,
    line_id: int | None = None,
    result: str | None = None,  # "ON_TIME" | "LATE" | "NO_STOCK" to filter
    min_time_taken_hours: float | None = None,
    max_time_taken_hours: float | None = None,
    current_user: User = Depends(require_logistics_or_admin),
    db: Session = Depends(get_db),
) -> list[HistoryItem]:
    """Read-only feeding history for a day: who requested, who fed, when, on-time."""
    return warehouse_service.get_history(
        db,
        day=day,
        day_from=day_from,
        day_to=day_to,
        line_id=line_id,
        result=result,
        min_time_taken_hours=min_time_taken_hours,
        max_time_taken_hours=max_time_taken_hours,
    )


@router.get("/history/export")
def export_history(
    day: date | None = None,
    day_from: date | None = None,
    day_to: date | None = None,
    line_id: int | None = None,
    result: str | None = None,
    min_time_taken_hours: float | None = None,
    max_time_taken_hours: float | None = None,
    current_user: User = Depends(require_logistics),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Download the same feeding history as an Excel file, for reconciling against SAP."""
    items = warehouse_service.get_history(
        db,
        day=day,
        day_from=day_from,
        day_to=day_to,
        line_id=line_id,
        result=result,
        min_time_taken_hours=min_time_taken_hours,
        max_time_taken_hours=max_time_taken_hours,
    )
    rows = [
        {
            "Production line": item.production_line,
            "Part number": item.part_number or "",
            "Material code": item.material_code,
            "Material description": item.material_desc or "",
            "UoM": item.uom or "",
            "Qty requested": item.qty_requested,
            "Qty fed": item.qty_fed,
            "Batches": ", ".join(item.batches),
            "HU / Storage units": ", ".join(item.hus),
            "Fed by": ", ".join(item.fed_by),
            "Requested by": item.requested_by_name,
            "Requested at": item.requested_at.strftime("%Y-%m-%d %H:%M") if item.requested_at else "",
            "Fed at": item.fed_at.strftime("%Y-%m-%d %H:%M") if item.fed_at else "",
            "Status": item.status,
            "Result": item.result or "",
            "Planned": "Yes" if item.is_planned else "No",
        }
        for item in items
    ]
    df = pd.DataFrame(rows)
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Feeding history")
    buffer.seek(0)
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="feeding_history.xlsx"'},
    )


@router.get("/no-stock-history", response_model=list[NoStockHistoryItem])
def get_no_stock_history(
    day: date | None = None,
    line_id: int | None = None,
    current_user: User = Depends(require_logistics),
    db: Session = Depends(get_db),
) -> list[NoStockHistoryItem]:
    return warehouse_service.list_no_stock_history(db, day, line_id)


@router.get("/feed-history", response_model=list[FeedHistoryRow])
def get_feed_history(
    day: date | None = None,
    line_id: int | None = None,
    material: str | None = None,
    current_user: User = Depends(require_logistics_or_admin),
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
        db,
        current_user,
        payload.hu,
        payload.qty,
        payload.line_id,
        payload.part_number_id,
        payload.allow_over_feed,
    )


@router.post(
    "/request-lines/{request_line_id}/manual-box", response_model=ScanResult
)
def add_manual_box(
    request_line_id: int,
    payload: ManualBoxRequest,
    current_user: User = Depends(require_procurement_or_admin),
    db: Session = Depends(get_db),
) -> ScanResult:
    """Feed a manually-entered box (HU + batch + qty) via procurement control.

    Same over-feed guard as a normal scan — capped to the line's remaining need.
    """
    return warehouse_service.add_manual_box(
        db, current_user, request_line_id, payload.hu, payload.batch, payload.qty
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


@router.patch(
    "/request-lines/{request_line_id}/no-stock", response_model=RequestLineRead
)
def mark_no_stock(
    request_line_id: int,
    payload: NoStockMarkRequest,
    current_user: User = Depends(require_logistics),
    db: Session = Depends(get_db),
) -> RequestLineRead:
    """Move a line out of queue when warehouse confirms no stock."""
    return warehouse_service.mark_no_stock(db, current_user, request_line_id, payload.reason)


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


@router.post("/requests/{request_id}/approve")
def approve_unplanned(
    request_id: int,
    payload: UnplannedApproveRequest | None = None,
    current_user: User = Depends(require_role("procurement", "admin")),
    db: Session = Depends(get_db),
) -> dict:
    """Approve an unplanned request (Plan B) for warehouse visibility.
    
    Procurement/admin only. Changes unplanned_status from PENDING to APPROVED.
    """
    return warehouse_service.approve_unplanned_request(
        db,
        current_user,
        request_id,
        payload,
    )


@router.post("/requests/{request_id}/reject")
def reject_unplanned(
    request_id: int,
    reason: str,
    current_user: User = Depends(require_role("procurement", "admin")),
    db: Session = Depends(get_db),
) -> dict:
    """Reject an unplanned request (Plan B) — warehouse will not see it.
    
    Procurement/admin only. Changes unplanned_status from PENDING to REJECTED.
    """
    return warehouse_service.reject_unplanned_request(
        db, current_user, request_id, reason
    )


@router.post("/return-lines/{request_line_id}/confirm")
def confirm_return_line(
    request_line_id: int,
    current_user: User = Depends(require_logistics),
    db: Session = Depends(get_db),
) -> dict:
    return warehouse_service.confirm_return(db, request_line_id, current_user)


@router.post("/return-lines/{request_line_id}/reject")
def reject_return_line(
    request_line_id: int,
    payload: ReturnRejectRequest,
    current_user: User = Depends(require_logistics),
    db: Session = Depends(get_db),
) -> dict:
    return warehouse_service.reject_return(
        db, request_line_id, payload.reason, current_user.id
    )
