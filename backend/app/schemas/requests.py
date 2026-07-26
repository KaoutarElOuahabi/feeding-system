"""Request/response schemas for production requests."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.requests import (
    UNPLANNED_REJECT_REASONS,
    RequestLineStatus,
    UnplannedStatus,
)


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


class PreparationRequestCreate(BaseModel):
    production_line_id: int | None = None
    material_code: str = Field(..., min_length=1, max_length=40)
    quantity: float = Field(..., gt=0)
    note: str | None = None


class MaterialReferenceRead(BaseModel):
    material_code: str
    description: str | None
    uom: str | None


class ReturnRequestCreate(BaseModel):
    qty_to_return: float = Field(..., gt=0)
    cause: str = Field(..., min_length=1, max_length=80)
    vda_hu_object: str = Field(..., min_length=1, max_length=120)
    note: str | None = None


class RequestLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    request_id: int
    material_code: str
    uom: str | None = None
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
    requested_by_name: str | None = None
    requested_by_personnel_id: str | None = None
    note: str | None
    is_planned: bool  # False = unplanned request (PN not in today's plan)
    # Procurement gate (unplanned requests only): PENDING / APPROVED / REJECTED, with
    # the reason when rejected — so the team leader sees the outcome on My Requests.
    unplanned_status: UnplannedStatus | None = None
    approved_at: datetime | None = None
    rejected_reason: str | None = None
    is_return: bool = False
    source_request_line_id: int | None = None
    created_at: datetime
    lines: list[RequestLineRead]


class UnplannedReject(BaseModel):
    """Procurement's reason for rejecting an unplanned request (constrained list)."""

    reason: str = Field(..., min_length=1, max_length=40)

    @field_validator("reason")
    @classmethod
    def _known_reason(cls, v: str) -> str:
        if v not in UNPLANNED_REJECT_REASONS:
            raise ValueError(
                f"reason must be one of: {', '.join(UNPLANNED_REJECT_REASONS)}"
            )
        return v
