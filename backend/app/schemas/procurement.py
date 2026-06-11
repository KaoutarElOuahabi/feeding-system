"""Schemas for the procurement loop (request more than the weekly quantity)."""

from datetime import datetime

from pydantic import BaseModel, Field

from app.models.procurement import ProcurementStatus


class ProcurementRequestCreate(BaseModel):
    """A team leader asks procurement for more of a PN+material this week."""

    production_line_id: int
    part_number_id: int
    material_code: str = Field(..., min_length=1, max_length=40)
    qty_requested: float = Field(..., gt=0)
    requester_comment: str | None = None


class ProcurementApprove(BaseModel):
    """Procurement approves a quantity (added back to the weekly remaining)."""

    qty_approved: float = Field(..., gt=0)
    procurement_comment: str | None = None  # optional note back to the requester


class ProcurementReject(BaseModel):
    """Procurement rejects the request with a reason."""

    procurement_comment: str = Field(..., min_length=1)  # reason (required)


class ProcurementRequestRead(BaseModel):
    """One procurement request with the people/place context for the queues."""

    id: int
    production_line_id: int
    production_line: str
    part_number_id: int
    part_number: str
    material_code: str
    material_desc: str | None
    uom: str | None
    qty_requested: float
    qty_approved: float | None
    status: ProcurementStatus
    requested_by_name: str
    requested_by_personnel_id: str
    accepted_by: int | None  # user id of the claimer (null until accepted)
    accepted_by_name: str | None  # who claimed it (null until accepted)
    requester_comment: str | None
    procurement_comment: str | None
    created_at: datetime
    decided_at: datetime | None
