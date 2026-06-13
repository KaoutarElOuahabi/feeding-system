"""Request/response schemas for production requests."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.requests import RequestLineStatus


class RequestLineCreate(BaseModel):
    material_code: str = Field(..., min_length=1, max_length=40)
    quantity: float = Field(..., gt=0)  # must be positive


class RequestCreate(BaseModel):
    production_line_id: int
    # Optional: the production flow now drives requests from the line's daily
    # plan, not a part number. Kept for the legacy BOM-based path / future use.
    part_number_id: int | None = None
    note: str | None = None
    lines: list[RequestLineCreate] = Field(..., min_length=1)


class RequestLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    request_id: int
    material_code: str
    quantity: float
    qty_fed: float  # how much the warehouse has scanned/fed so far
    status: RequestLineStatus
    storage_unit: str | None
    prepared_at: datetime | None
    received_at: datetime | None
    created_at: datetime


class RequestRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    production_line_id: int
    part_number_id: int | None
    requested_by: int
    note: str | None
    is_planned: bool  # False = unplanned request (PN not in today's plan)
    created_at: datetime
    lines: list[RequestLineRead]
