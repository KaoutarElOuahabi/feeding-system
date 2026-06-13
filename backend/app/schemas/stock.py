"""Schemas for the stock-history view (per material, per week)."""

from datetime import date

from pydantic import BaseModel


class StockHistoryRow(BaseModel):
    """One material's weekly stock picture: starting − fed = remaining, vs plan.

    ``qty_remaining`` is the live stock (latest LT10 snapshot); ``qty_fed`` is what
    was scanned/fed this week; ``qty_starting`` is back-calculated as remaining + fed.
    ``flag`` compares consumption to the weekly plan: OVER = fed beyond plan, UNDER =
    within plan (saved), None = no plan for the material this week.
    """

    material_code: str
    description: str | None
    uom: str | None
    qty_planned: float  # weekly plan total for this material (all lines/PNs)
    qty_starting: float
    qty_fed: float
    qty_remaining: float
    flag: str | None  # "OVER" | "UNDER" | None


class StockHistory(BaseModel):
    """The stock history for one week, with the week it covers."""

    week_start: date  # Monday of the covered week
    rows: list[StockHistoryRow]
