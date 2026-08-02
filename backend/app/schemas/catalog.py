"""Read schemas for catalog/master-data endpoints."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ProductionLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    is_active: bool
    is_zone: bool


class PartNumberRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    part_number: str
    production_line_id: int
    description: str | None
    # True if this PN has a daily_plan entry for today on its line. The New Request
    # screen groups PNs into "Planned this week" vs "Not in this week's plan"; picking an
    # unplanned one sends an unplanned request (materials still load from the BOM).
    planned_today: bool = False


class BomMaterialRead(BaseModel):
    """A part number's BOM material with current restriction state.

    Used for an UNPLANNED part number, where the team leader adds the materials
    they need from the BOM.
    """

    material_code: str
    description: str | None
    uom: str | None
    # Stock Control: a blocked (frozen) material can't be added even on an unplanned
    # request (freeze is absolute). A max-cap remains visible here so the UI can
    # show a capped-but-addable state.
    frozen: bool = False
    cap_qty: float | None = None
    qty_weekly_remaining: float = 0.0
    qty_weekly_used: float = 0.0


class MaterialStockRead(BaseModel):
    """A BOM material for a part number, with its current aggregated stock."""

    material_code: str
    description: str | None
    qty_per_unit: float | None
    qty_in_stock: float  # summed across all storage locations (0 if none)
    stock_last_updated: datetime | None


class PartMaterialPlanRead(BaseModel):
    """One of a part number's materials with its weekly quantity picture.

    Used by the team-leader Production New screen. NO stock is exposed here —
    team leaders see only planned/remaining; stock stays on the warehouse side.
    Weekly limits are per (part_number, material).
    """

    material_code: str
    description: str | None
    uom: str | None
    qty_planned_today: float  # today's plan for this PN+material
    qty_weekly_total: float  # sum of the PN+material's planned days Mon–Sat
    qty_weekly_used: float  # this week's non-cancelled requests for this PN+material
    qty_weekly_fed: float  # this week's fed quantity (warehouse scans) for this PN+material
    qty_weekly_remaining: float  # 0 if frozen else max(total - used + adjustment, 0)
    # Stock Control restriction state (admin). frozen -> Blocked; cap_qty set ->
    # Max cap (weekly maximum). The team-leader BOM list renders these states.
    frozen: bool = False
    cap_qty: float | None = None


class PartMaterialStockRead(BaseModel):
    """Read-only stock visibility for one PN material (team-leader info panel)."""

    material_code: str
    description: str | None
    uom: str | None
    qty_in_wip: float  # subset considered in-hand/WIP (storage_bin 325*)


class DailyPlanItemRead(BaseModel):
    """One material planned today for a line, tracked against the weekly quantity.

    Quantities are gated by the week's total (Mon–Sat) rather than a daily limit:
    a material may be requested beyond today's plan as long as the week still has
    remaining quantity. Includes the material's description/uom and current
    aggregated stock so the Production New screen can render everything without a
    separate lookup.
    """

    material_code: str
    description: str | None
    uom: str | None
    qty_planned_today: float  # today's daily plan
    qty_weekly_total: float  # sum of all planned days Mon–Sat this week
    qty_weekly_used: float  # summed across this week's non-cancelled request lines
    qty_weekly_remaining: float  # max(weekly_total - weekly_used, 0)
    already_requested_this_week: float  # explicit alias of qty_weekly_used
    weekly_planned: float  # explicit alias of qty_weekly_total
    weekly_remaining: float  # explicit alias of qty_weekly_remaining
    qty_in_stock: float  # summed across all storage locations (0 if none)
