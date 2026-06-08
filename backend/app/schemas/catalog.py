"""Read schemas for catalog/master-data endpoints."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ProductionLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    is_active: bool


class PartNumberRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    part_number: str
    production_line_id: int
    description: str | None


class MaterialStockRead(BaseModel):
    """A BOM material for a part number, with its current aggregated stock."""

    material_code: str
    description: str | None
    qty_per_unit: float | None
    qty_in_stock: float  # summed across all storage locations (0 if none)
    stock_last_updated: datetime | None


class DailyPlanItemRead(BaseModel):
    """One material's daily plan for a line: needed, already requested, remaining."""

    material_code: str
    qty_needed_today: float
    qty_requested_today: float  # summed across today's non-cancelled request lines
    qty_remaining: float  # max(needed - requested, 0)
