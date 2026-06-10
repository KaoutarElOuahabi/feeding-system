"""Schemas for the warehouse/logistics endpoints."""

from datetime import datetime

from pydantic import BaseModel, Field

from app.models.requests import RequestLineStatus


class WarehouseQueueItem(BaseModel):
    """One request line in the warehouse queue, with feeding progress."""

    request_line_id: int
    request_id: int
    production_line_id: int
    production_line: str
    part_number: str | None
    material_code: str
    material_desc: str | None
    qty_requested: float
    qty_fed: float
    qty_in_stock: float
    requested_at: datetime
    status: RequestLineStatus


class ScanRequest(BaseModel):
    """Scan an HU box. Material, quantity and bin are read from stock by HU."""

    hu: str = Field(..., min_length=1, max_length=40)
    # Optional partial quantity; defaults to the whole box's stock when omitted.
    qty: float | None = Field(default=None, gt=0)
    # Optional production-line filter when the same material is open on several lines.
    line_id: int | None = None


class ScanResult(BaseModel):
    """Outcome of one HU scan: what was fed and where the line stands now."""

    scan_id: int
    request_line_id: int
    material_code: str
    hu: str
    storage_bin: str | None
    qty_scanned: float
    qty_fed: float  # line total fed so far
    qty_requested: float
    status: RequestLineStatus


class ScanRecord(BaseModel):
    """One recorded (non-voided) scan on a request line, for review/undo."""

    scan_id: int
    request_line_id: int
    hu: str
    qty_scanned: float
    storage_bin: str | None
    scanned_at: datetime


class UndoResult(BaseModel):
    """Outcome of undoing a scan: where the line stands after the reversal."""

    scan_id: int
    request_line_id: int
    qty_fed: float  # line total fed after the undo
    qty_requested: float
    status: RequestLineStatus
