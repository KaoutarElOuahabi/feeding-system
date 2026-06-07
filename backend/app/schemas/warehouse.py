"""Schemas for the warehouse/logistics endpoints."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.requests import RequestLineStatus


class WarehouseQueueItem(BaseModel):
    """One open (SENT) request line, mirroring the v_open_requests view."""

    request_line_id: int
    request_id: int
    production_line_id: int
    production_line: str
    part_number: str | None
    material_code: str
    material_desc: str | None
    qty_requested: float
    qty_in_stock: float
    requested_at: datetime
    status: RequestLineStatus


class ScanRequest(BaseModel):
    material_code: str = Field(..., min_length=1, max_length=40)
    storage_unit: str = Field(..., min_length=1, max_length=30)


class ScanResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    request_id: int
    material_code: str
    quantity: float
    status: RequestLineStatus
    storage_unit: str | None
    prepared_by: int | None
    prepared_at: datetime | None
