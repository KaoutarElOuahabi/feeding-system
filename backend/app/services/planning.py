"""Weekly quantity tracking keyed by part number + material (Stage A).

The weekly limit is per (part_number, material), NOT pooled at line level: the
same shared RM can have a separate allowance under each PN. Physical stock stays
one shared pool per material and is handled elsewhere (warehouse), never here.

    weekly_remaining = 0 if frozen
                       else max(weekly_total - weekly_used + manual_adjustment, 0)
"""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.dates import plan_week_range, request_week_range, week_start
from app.models.master_data import DailyPlan, Material, PartNumber, WeeklyAdjustment
from app.models.requests import Request, RequestLine, RequestLineStatus


@dataclass
class PartMaterialPlan:
    material_code: str
    description: str | None
    uom: str | None
    qty_planned_today: float
    qty_weekly_total: float
    qty_weekly_used: float  # requested this week (non-cancelled)
    qty_weekly_fed: float  # fed this week (warehouse scans, non-cancelled)
    qty_weekly_remaining: float
    # Stock Control restriction state for this PN+material this week.
    # frozen -> Blocked (cannot be requested). When not frozen and a max-cap is set,
    # ``cap_qty`` is the weekly maximum (qty_weekly_remaining is what's still allowed).
    frozen: bool = False
    cap_qty: float | None = None


def _sum_by_material(db: Session, stmt) -> dict[str, float]:
    return {code: float(total or 0) for code, total in db.execute(stmt).all()}


def weekly_figures(db: Session, part_number_id: int) -> dict[str, PartMaterialPlan]:
    """Per-material weekly picture for one part number, keyed by material_code.

    Covers every material the PN plans this week (or that has activity/an override
    this week). Materials simply not planned this week are omitted.
    """
    today = datetime.now(UTC).date()
    plan_start, plan_end = plan_week_range(today)
    req_start, req_end = request_week_range(today)
    wk = week_start(today)
    line_id = db.scalar(
        select(PartNumber.production_line_id).where(PartNumber.id == part_number_id)
    )
    if line_id is None:
        return {}

    planned_today = _sum_by_material(
        db,
        select(DailyPlan.material_code, func.sum(DailyPlan.qty_needed_today))
        .where(
            DailyPlan.production_line_id == line_id,
            DailyPlan.part_number_id == part_number_id,
            DailyPlan.plan_date == today,
        )
        .group_by(DailyPlan.material_code),
    )
    weekly_total = _sum_by_material(
        db,
        select(DailyPlan.material_code, func.sum(DailyPlan.qty_needed_today))
        .where(
            DailyPlan.production_line_id == line_id,
            DailyPlan.part_number_id == part_number_id,
            DailyPlan.plan_date >= plan_start,
            DailyPlan.plan_date < plan_end,
        )
        .group_by(DailyPlan.material_code),
    )
    weekly_used = _sum_by_material(
        db,
        select(RequestLine.material_code, func.sum(RequestLine.quantity))
        .join(Request, Request.id == RequestLine.request_id)
        .where(
            Request.production_line_id == line_id,
            Request.part_number_id == part_number_id,
            Request.is_return.is_(False),
            Request.created_at >= req_start,
            Request.created_at < req_end,
            RequestLine.status != RequestLineStatus.CANCELLED,
        )
        .group_by(RequestLine.material_code),
    )
    weekly_fed = _sum_by_material(
        db,
        select(RequestLine.material_code, func.sum(RequestLine.qty_fed))
        .join(Request, Request.id == RequestLine.request_id)
        .where(
            Request.production_line_id == line_id,
            Request.part_number_id == part_number_id,
            Request.is_return.is_(False),
            Request.created_at >= req_start,
            Request.created_at < req_end,
            RequestLine.status != RequestLineStatus.CANCELLED,
        )
        .group_by(RequestLine.material_code),
    )
    adjustments = {
        code: (float(adj or 0), bool(frozen))
        for code, adj, frozen in db.execute(
            select(
                WeeklyAdjustment.material_code,
                WeeklyAdjustment.manual_adjustment,
                WeeklyAdjustment.frozen,
            ).where(
                WeeklyAdjustment.week_start == wk,
                WeeklyAdjustment.part_number_id == part_number_id,
            )
        ).all()
    }

    codes = set(weekly_total) | set(planned_today) | set(weekly_used) | set(adjustments)
    if not codes:
        return {}

    meta = {
        code: (desc, uom)
        for code, desc, uom in db.execute(
            select(Material.material_code, Material.description, Material.uom).where(
                Material.material_code.in_(codes)
            )
        ).all()
    }

    result: dict[str, PartMaterialPlan] = {}
    for code in codes:
        total = weekly_total.get(code, 0.0)
        used = weekly_used.get(code, 0.0)
        adj, frozen = adjustments.get(code, (0.0, False))
        remaining = 0.0 if frozen else max(total - used + adj, 0.0)
        # A non-zero adjustment on an unfrozen material is a Stock Control "max cap":
        # the effective weekly maximum is total + adj (so remaining = max(cap - used, 0)).
        cap_qty = max(total + adj, 0.0) if (not frozen and adj != 0.0) else None
        desc, uom = meta.get(code, (None, None))
        result[code] = PartMaterialPlan(
            material_code=code,
            description=desc,
            uom=uom,
            qty_planned_today=planned_today.get(code, 0.0),
            qty_weekly_total=total,
            qty_weekly_used=used,
            qty_weekly_fed=weekly_fed.get(code, 0.0),
            qty_weekly_remaining=remaining,
            frozen=frozen,
            cap_qty=cap_qty,
        )
    return result


def part_material_plan(db: Session, part_number_id: int) -> list[PartMaterialPlan]:
    """Sorted list of the PN's materials with their weekly figures (no stock).

    Excludes materials classified ``request_scope='PREP'`` (preparation-only —
    they need to be prepped into a HALB before reaching the line, so a team
    leader shouldn't request them directly). Unclassified materials (no scope
    set yet) stay visible here — display-only filter, never touches the weekly
    figures/validation math above.
    """
    figures = weekly_figures(db, part_number_id)
    if not figures:
        return []
    codes = list(figures.keys())
    prep_only = set(
        db.scalars(
            select(Material.material_code).where(
                Material.material_code.in_(codes),
                Material.request_scope == "PREP",
            )
        ).all()
    )
    return sorted(
        (fig for code, fig in figures.items() if code not in prep_only),
        key=lambda p: p.material_code,
    )


def weekly_remaining_by_pn_material(db: Session, part_number_id: int) -> dict[str, float]:
    """material_code -> weekly remaining, for request validation."""
    return {
        code: fig.qty_weekly_remaining
        for code, fig in weekly_figures(db, part_number_id).items()
    }
