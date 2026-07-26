"""Schemas for the Stock Control page (admin only).

A restriction is held in ``weekly_adjustments`` for the current week:
  * Block  -> ``frozen = True`` (the material can't be requested at all);
  * Max cap -> ``manual_adjustment`` set so the weekly remaining is capped to a
    chosen maximum (``weekly_remaining = max(cap - used, 0)``).
"""

from pydantic import BaseModel, Field


class PartNumberOption(BaseModel):
    """A part number whose BOM uses a material — for the add-restriction picker."""

    part_number_id: int
    part_number: str
    production_line: str


class RestrictionTarget(BaseModel):
    """A material plus every part number that uses it (drives the add form)."""

    material_code: str
    description: str | None
    uom: str | None
    part_numbers: list[PartNumberOption]


class RestrictionRow(BaseModel):
    """One active restriction this week (a material blocked or capped on a scope)."""

    material_code: str
    material_desc: str | None
    uom: str | None
    # None = the restriction covers every PN that uses the material ("All PNs").
    part_number_id: int | None
    part_number: str | None
    scope_label: str  # "All PNs" or a specific part number
    restriction_type: str  # "BLOCK" | "CAP"
    cap_qty: float | None  # weekly maximum when CAP
    qty_weekly_requested: float  # requested this week (non-cancelled)
    qty_weekly_fed: float  # physically fed this week (hard cap consumption)
    qty_weekly_pending: float  # requested but not yet fed
    comment: str | None = None


class RestrictionCreate(BaseModel):
    """Block a material or cap its weekly quantity — on one PN or every PN using it."""

    material_code: str = Field(..., min_length=1, max_length=40)
    # None = apply to every part number whose BOM uses the material ("All PNs").
    part_number_id: int | None = None
    restriction_type: str = Field(..., pattern="^(BLOCK|CAP)$")
    cap_qty: float | None = Field(default=None, ge=0)  # required when type == CAP
    comment: str | None = None


class RestrictionRemove(BaseModel):
    """Lift a restriction (back to normal) — on one PN or every PN using it."""

    material_code: str = Field(..., min_length=1, max_length=40)
    part_number_id: int | None = None
