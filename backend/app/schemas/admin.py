"""Admin schemas: line assignment and weekly freeze/release overrides."""

from pydantic import BaseModel, Field


class UserLinesUpdate(BaseModel):
    """Replace a team leader's assigned lines with this exact set."""

    line_ids: list[int] = Field(default_factory=list)


class WeeklyAdjustmentSet(BaseModel):
    """Manually freeze or release a PN+material for the current week."""

    part_number_id: int
    material_code: str = Field(..., min_length=1, max_length=40)
    # Signed: negative reduces the weekly allowance, positive adds (a release).
    manual_adjustment: float = 0.0
    frozen: bool = False  # hard-force remaining to 0 regardless of plan
    comment: str | None = None


class WeeklyAdjustmentRead(BaseModel):
    part_number_id: int
    material_code: str
    manual_adjustment: float
    frozen: bool
    comment: str | None
    qty_weekly_remaining: float  # resulting remaining after this override
