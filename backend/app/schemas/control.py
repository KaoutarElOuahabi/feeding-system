"""Schemas for the control / freeze list (admin + procurement)."""

from pydantic import BaseModel, Field


class ControlMaterialRow(BaseModel):
    """A PN+material that is at / near / over its weekly plan (or frozen).

    ``flag`` is the consumption status against the weekly plan; ``frozen`` is the
    separate hard block (team leaders cannot request a frozen material at all).
    """

    production_line_id: int
    production_line: str
    part_number_id: int
    part_number: str
    material_code: str
    material_desc: str | None
    uom: str | None
    qty_weekly_total: float
    qty_weekly_used: float  # requested this week (non-cancelled)
    qty_weekly_fed: float  # fed this week (warehouse scans)
    qty_weekly_remaining: float
    manual_adjustment: float  # procurement add-backs / manual reductions this week
    frozen: bool
    flag: str  # "OVER" | "AT_LIMIT" | "NEAR"


class FreezeSet(BaseModel):
    """Freeze (block) or unfreeze a PN+material for the current week."""

    part_number_id: int
    material_code: str = Field(..., min_length=1, max_length=40)
    frozen: bool
    comment: str | None = None
