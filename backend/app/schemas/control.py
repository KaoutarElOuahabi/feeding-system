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


# --- Freeze-by-material (V1 Step 7) -----------------------------------------
class MaterialSearchRow(BaseModel):
    """A raw material (used in some BOM), for the freeze-by-material picker."""

    material_code: str
    description: str | None
    uom: str | None


class MaterialUsageRow(BaseModel):
    """One (line, PN) that uses a material in its BOM, with its freeze state."""

    production_line_id: int
    production_line: str
    part_number_id: int
    part_number: str
    qty_per_unit: float | None  # how much of the material the PN's BOM needs per unit
    frozen: bool  # frozen for this material on this PN this week


class MaterialUsage(BaseModel):
    """Everywhere a material is used (across lines/PNs) plus its current freeze state."""

    material_code: str
    description: str | None
    uom: str | None
    usage: list[MaterialUsageRow]


class MaterialFreezeSet(BaseModel):
    """Freeze/unfreeze a material — everywhere it's used, or on one PN.

    ``part_number_id`` None freezes the material across EVERY part number whose BOM
    uses it; set it to freeze only that one PN. Current week only (like FreezeSet).
    """

    material_code: str = Field(..., min_length=1, max_length=40)
    frozen: bool
    part_number_id: int | None = None  # None = all PNs that use the material
    comment: str | None = None
