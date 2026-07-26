"""Schemas for the warehouse/logistics endpoints."""

from datetime import date, datetime

from pydantic import BaseModel, Field

from app.models.requests import RequestLineStatus


class WarehouseQueueItem(BaseModel):
    """One request line in the warehouse queue, with feeding progress."""

    request_line_id: int
    request_id: int
    production_line_id: int
    production_line: str
    part_number_id: int | None = None
    part_number: str | None
    material_code: str
    material_desc: str | None
    uom: str | None = None
    qty_requested: float
    qty_fed: float
    qty_in_stock: float
    qty_in_wip: float = 0.0
    # Plan context for this material on this line/PN, so the warehouse can spot an
    # abnormal request (e.g. 100,000 against a weekly plan of 9,000) before feeding.
    # Null when the request isn't tied to a part number with a plan.
    qty_planned_today: float | None
    qty_weekly_total: float | None
    requested_at: datetime
    # Who raised the request — for traceability and warehouse coordination.
    requested_by_name: str
    requested_by_personnel_id: str
    requested_by_role: str | None = None
    status: RequestLineStatus
    received_at: datetime | None = None
    # False = unplanned request (PN not in today's plan): shown only on the
    # warehouse's Unplanned view, never the planned board/queue.
    is_planned: bool = True
    # Procurement gate for unplanned rows: PENDING (locked, "Waiting procurement"),
    # APPROVED (feedable, timer from approved_at) or REJECTED (greyed, with reason).
    # NULL for planned rows. The warehouse uses this to lock/unlock the scan action.
    unplanned_status: str | None = None
    approved_at: datetime | None = None
    rejected_reason: str | None = None
    # Return flow metadata.
    is_return: bool = False
    source_request_line_id: int | None = None
    note: str | None = None
    actioned_by_name: str | None = None
    actioned_at: datetime | None = None
    no_stock_reason: str | None = None
    no_stock_by_name: str | None = None
    no_stock_at: datetime | None = None


class NoStockMarkRequest(BaseModel):
    reason: str = Field(..., min_length=1, max_length=200)


class NoStockHistoryItem(BaseModel):
    request_line_id: int
    request_id: int
    production_line_id: int
    production_line: str
    part_number: str | None
    material_code: str
    material_desc: str | None
    uom: str | None = None
    qty_requested: float
    qty_fed: float
    requested_by_name: str
    requested_by_personnel_id: str
    requested_at: datetime
    no_stock_reason: str
    no_stock_by_name: str | None
    no_stock_at: datetime


class ReturnRejectRequest(BaseModel):
    reason: str = Field(..., min_length=1, max_length=200)


class MaterialKpiRead(BaseModel):
    stock_qty: float
    week_planned: float
    requested_today: float
    fed_this_week: float
    still_to_feed: float


class UnplannedApprovalLine(BaseModel):
    request_line_id: int
    material_code: str
    description: str | None
    uom: str | None
    quantity: float


class UnplannedApprovalLineUpdate(BaseModel):
    request_line_id: int
    quantity: float = Field(..., gt=0)


class UnplannedApproveRequest(BaseModel):
    lines: list[UnplannedApprovalLineUpdate] = Field(default_factory=list)


class UnplannedApprovalItem(BaseModel):
    request_id: int
    requested_by_name: str
    requested_by_personnel_id: str
    production_line: str
    part_number: str | None
    reason: str | None
    lines: list[UnplannedApprovalLine]
    created_at: datetime


class ScanRequest(BaseModel):
    """Scan an HU box. Material, quantity and bin are read from stock by HU."""

    hu: str = Field(..., min_length=1, max_length=40)
    # Optional partial quantity; defaults to the whole box's stock when omitted.
    qty: float | None = Field(default=None, gt=0)
    # Optional production-line filter when the same material is open on several lines.
    line_id: int | None = None
    # Optional part-number filter when the same material is open on one line for
    # several PNs.
    part_number_id: int | None = None
    # MOQ override: when true, skip the over-feed guard and feed the full amount
    # even if it exceeds what the line still needs (e.g. the box/pack size is
    # bigger than the requested quantity and cannot be split).
    allow_over_feed: bool = False


class ManualBoxRequest(BaseModel):
    """Feed a manually-entered box (HU + qty) into a request line.

    For old/leftover stock not in the latest LT10 import — no stock lookup; the
    warehouse vouches for the physical box. Still capped by the over-feed guard.
    """

    hu: str = Field(..., min_length=1, max_length=40)
    batch: str = Field(..., min_length=1, max_length=40)
    qty: float = Field(..., gt=0)


class ScanResult(BaseModel):
    """Outcome of one HU scan: what was fed and where the line stands now."""

    scan_id: int
    request_line_id: int
    material_code: str
    hu: str
    storage_bin: str | None
    qty_scanned: float  # what was actually fed (capped to remaining need)
    qty_fed: float  # line total fed so far
    qty_requested: float
    status: RequestLineStatus
    # Over-feed guard: True when the scan was capped to the line's remaining need;
    # qty_left_in_box is the excess that was NOT fed and stays in the box.
    over_fed_capped: bool = False
    qty_left_in_box: float = 0.0
    # UI-friendly cap metadata for the warehouse operator.
    capped: bool = False
    capped_from: float | None = None
    capped_to: float | None = None
    cap_message: str | None = None


class StockBox(BaseModel):
    """One available HU box for a material, in FIFO pick order.

    FIFO: "INV-" batches first, then numeric batches smallest-first (oldest). The
    first box carries ``take_first``; the batch shows on every box for traceability.
    """

    hu: str
    batch: str | None
    storage_bin: str | None
    storage_type: str | None
    quantity: float
    take_first: bool


class ScanEditRequest(BaseModel):
    """Correct a scan's quantity. Adjusts stock by the delta; the scan is kept and
    stamped with who/when (never hard-deleted)."""

    qty: float = Field(..., gt=0)


class ScanRecord(BaseModel):
    """One recorded (non-voided) scan on a request line, for review/edit/remove."""

    scan_id: int
    request_line_id: int
    hu: str
    qty_scanned: float
    storage_bin: str | None
    scanned_at: datetime
    edited_at: datetime | None = None  # set when the qty was corrected in place


class UndoResult(BaseModel):
    """Outcome of undoing a scan: where the line stands after the reversal."""

    scan_id: int
    request_line_id: int
    qty_fed: float  # line total fed after the undo
    qty_requested: float
    status: RequestLineStatus


class HistoryItem(BaseModel):
    """One processed request line for the traceability history (read-only).

    Proves who requested what, who fed it, when, and whether it was on time.
    ``result`` is ON_TIME / LATE against the 2h feeding target, or null when the
    line was never fed (no scans yet, or cancelled).
    """

    request_line_id: int
    request_id: int
    material_code: str
    material_desc: str | None
    uom: str | None = None
    production_line: str
    part_number: str | None
    qty_requested: float
    qty_fed: float
    requested_by_name: str
    requested_by_personnel_id: str
    fed_by: list[str]  # distinct scanner names (who physically fed it)
    hus: list[str]  # distinct HUs scanned/fed for this line
    batches: list[str]  # distinct batch numbers fed, for traceability
    requested_at: datetime
    fed_at: datetime | None  # time of the last scan (~ when feeding finished)
    received_at: datetime | None  # destination acknowledgement timestamp (requester confirm)
    time_taken_seconds: float | None  # request -> last scan; null if never fed
    result: str | None  # "ON_TIME" | "LATE" | None
    status: RequestLineStatus
    is_planned: bool = True  # False = unplanned request (shown with an Unplanned badge)


class FeedHistoryRow(BaseModel):
    """One frozen feed record (one box fed), from the permanent feed_history table.

    Written when a line is marked done and never touched by stock/plan re-imports —
    a denormalised, immutable snapshot of what was physically fed, filed by date.
    """

    id: int
    feed_date: date
    material_code: str
    material_desc: str | None
    batch: str
    hu: str
    qty: float
    uom: str | None
    production_line: str | None
    part_number: str | None
    fed_by_name: str | None
    fed_by_personnel_id: str | None
    fed_at: datetime
    request_line_id: int | None
    qty_requested: float | None
