"""Stock history: per material, per week — starting − fed = remaining, vs plan.

This is the proof of consumption control over time. Nothing extra is uploaded:
the figures are derived from data already captured.

    qty_remaining = live stock (sum of the latest LT10 snapshot)
    qty_fed       = quantity scanned/fed this week (non-voided scans)
    qty_starting  = qty_remaining + qty_fed   (back-calculated)
    qty_planned   = the weekly plan total for the material (all lines/PNs)

Under plan (fed ≤ planned) is "saved"; over plan is flagged. Because stock is a
live snapshot (no historical snapshots are stored), the starting/remaining pair is
exact for the current week and approximate for past weeks — the fed-vs-plan
comparison, however, is exact for any week (it reads that week's scans and plan).
"""

from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.dates import plan_week_range, week_start
from app.models.master_data import DailyPlan, Material
from app.models.requests import RequestLine, Scan
from app.models.stock import Stock
from app.schemas.stock import StockHistory, StockHistoryRow


_META_CHUNK_SIZE = 500


def _load_material_meta(db: Session, codes: set[str]) -> dict[str, tuple[str | None, str | None]]:
    """Load material description/uom in safe chunks.

    Large historical datasets can exceed SQLite's host-parameter limit when a
    single IN (...) list is too long. Chunking keeps the query reliable across
    both SQLite and PostgreSQL deployments.
    """
    if not codes:
        return {}

    code_list = sorted(codes)
    meta: dict[str, tuple[str | None, str | None]] = {}
    for i in range(0, len(code_list), _META_CHUNK_SIZE):
        chunk = code_list[i : i + _META_CHUNK_SIZE]
        for code, desc, uom in db.execute(
            select(Material.material_code, Material.description, Material.uom).where(
                Material.material_code.in_(chunk)
            )
        ).all():
            meta[code] = (desc, uom)
    return meta


def stock_history(db: Session, week: date | None = None) -> StockHistory:
    """Per-material starting/fed/remaining + weekly plan for the week of ``week``."""
    today = datetime.now(UTC).date()
    wk = week_start(week or today)
    plan_start, plan_end = plan_week_range(wk)
    fed_start = datetime.combine(wk, time.min)
    fed_end = fed_start + timedelta(days=7)

    # Live stock per material (latest LT10 snapshot).
    remaining = {
        code: float(qty or 0)
        for code, qty in db.execute(
            select(Stock.material_code, func.sum(Stock.quantity))
            .group_by(Stock.material_code)
            .having(func.sum(Stock.quantity) > 0)
        ).all()
    }

    # Fed this week: non-voided scans, by the request line's material.
    fed = {
        code: float(qty or 0)
        for code, qty in db.execute(
            select(RequestLine.material_code, func.sum(Scan.qty_scanned))
            .join(Scan, Scan.request_line_id == RequestLine.id)
            .where(
                Scan.voided.is_(False),
                Scan.scanned_at >= fed_start,
                Scan.scanned_at < fed_end,
            )
            .group_by(RequestLine.material_code)
        ).all()
    }

    # Weekly plan total per material (summed across every line / part number).
    planned = {
        code: float(qty or 0)
        for code, qty in db.execute(
            select(DailyPlan.material_code, func.sum(DailyPlan.qty_needed_today))
            .where(DailyPlan.plan_date >= plan_start, DailyPlan.plan_date < plan_end)
            .group_by(DailyPlan.material_code)
        ).all()
    }

    codes = set(remaining) | set(fed) | set(planned)
    if not codes:
        return StockHistory(week_start=wk, rows=[])

    meta = _load_material_meta(db, codes)

    rows: list[StockHistoryRow] = []
    for code in codes:
        rem = remaining.get(code, 0.0)
        fed_qty = fed.get(code, 0.0)
        plan_qty = planned.get(code, 0.0)
        desc, uom = meta.get(code, (None, None))
        flag = None
        if plan_qty > 0:
            flag = "OVER" if fed_qty > plan_qty else "UNDER"
        rows.append(
            StockHistoryRow(
                material_code=code,
                description=desc,
                uom=uom,
                qty_planned=plan_qty,
                qty_starting=rem + fed_qty,
                qty_fed=fed_qty,
                qty_remaining=rem,
                flag=flag,
            )
        )

    # Over-plan first (the flagged ones), then most-fed, then by code.
    order = {"OVER": 0, "UNDER": 1, None: 2}
    rows.sort(key=lambda r: (order.get(r.flag, 2), -r.qty_fed, r.material_code))
    return StockHistory(week_start=wk, rows=rows)
