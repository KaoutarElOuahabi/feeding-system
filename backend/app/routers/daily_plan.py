"""Today's daily plan for a production line (read).

For each material planned for today on the given line, reports today's planned
quantity plus the weekly picture: the week's total (Mon–Sat), how much has
already been requested this week, and how much of the week remains.
"""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dates import plan_week_range, request_week_range, week_start
from app.core.security import get_current_user
from app.models.master_data import DailyPlan, Material, WeeklyAdjustment
from app.models.requests import Request, RequestLine, RequestLineStatus
from app.models.stock import Stock
from app.schemas.catalog import DailyPlanItemRead

router = APIRouter(tags=["catalog"], dependencies=[Depends(get_current_user)])


@router.get("/daily-plan/today", response_model=list[DailyPlanItemRead])
def daily_plan_today(
    line_id: int = Query(..., description="Production line id"),
    part_number_id: int | None = Query(None, description="Optional part number id"),
    db: Session = Depends(get_db),
) -> list[DailyPlanItemRead]:
    # "Today" is the UTC calendar day, matching how request timestamps are stored
    # (naive UTC). The week windows share that same UTC Monday start.
    today = datetime.now(UTC).date()
    plan_start, plan_end = plan_week_range(today)
    req_start, req_end = request_week_range(today)
    wk = week_start(today)

    adjustments: dict[str, tuple[float, bool]] = {}
    if part_number_id is not None:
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

    # This week's total planned quantity per material (sum of the Mon–Sat rows).
    weekly_total_stmt = select(
        DailyPlan.material_code.label("material_code"),
        func.sum(DailyPlan.qty_needed_today).label("qty_total"),
    ).where(
        DailyPlan.production_line_id == line_id,
        DailyPlan.plan_date >= plan_start,
        DailyPlan.plan_date < plan_end,
    )
    if part_number_id is not None:
        weekly_total_stmt = weekly_total_stmt.where(
            DailyPlan.part_number_id == part_number_id
        )
    weekly_total = weekly_total_stmt.group_by(DailyPlan.material_code).subquery()

    # How much of each material has already been requested this week on this line.
    # Cancelled lines don't count — cancelling frees the allowance back up.
    weekly_used_stmt = (
        select(
            RequestLine.material_code.label("material_code"),
            func.sum(RequestLine.quantity).label("qty_used"),
        )
        .join(Request, Request.id == RequestLine.request_id)
        .where(
            Request.production_line_id == line_id,
            Request.is_return.is_(False),
            Request.created_at >= req_start,
            Request.created_at < req_end,
            RequestLine.status != RequestLineStatus.CANCELLED,
        )
    )
    if part_number_id is not None:
        weekly_used_stmt = weekly_used_stmt.where(Request.part_number_id == part_number_id)
    weekly_used = weekly_used_stmt.group_by(RequestLine.material_code).subquery()

    # Current stock summed across all storage locations.
    stock_summary = (
        select(
            Stock.material_code.label("material_code"),
            func.sum(Stock.quantity).label("qty_in_stock"),
        )
        .group_by(Stock.material_code)
        .subquery()
    )

    daily_stmt = (
        select(
            DailyPlan.material_code,
            Material.description,
            Material.uom,
            DailyPlan.qty_needed_today.label("qty_planned_today"),
            weekly_total.c.qty_total,
            weekly_used.c.qty_used,
            stock_summary.c.qty_in_stock,
        )
        .join(Material, Material.material_code == DailyPlan.material_code)
        .outerjoin(weekly_total, weekly_total.c.material_code == DailyPlan.material_code)
        .outerjoin(weekly_used, weekly_used.c.material_code == DailyPlan.material_code)
        .outerjoin(stock_summary, stock_summary.c.material_code == DailyPlan.material_code)
        .where(
            DailyPlan.plan_date == today,
            DailyPlan.production_line_id == line_id,
        )
    )
    if part_number_id is not None:
        daily_stmt = daily_stmt.where(DailyPlan.part_number_id == part_number_id)

    rows = db.execute(daily_stmt.order_by(DailyPlan.material_code)).all()

    items: list[DailyPlanItemRead] = []
    for row in rows:
        planned_today = float(row.qty_planned_today)
        # weekly_total normally includes today's row; fall back to today's plan
        # for the unusual case where today is outside the Mon–Sat window.
        weekly_total_qty = float(row.qty_total) if row.qty_total is not None else planned_today
        weekly_used_qty = float(row.qty_used) if row.qty_used is not None else 0.0
        adjustment, frozen = adjustments.get(row.material_code, (0.0, False))
        weekly_remaining_qty = (
            0.0
            if frozen
            else max(weekly_total_qty + adjustment - weekly_used_qty, 0.0)
        )
        items.append(
            DailyPlanItemRead(
                material_code=row.material_code,
                description=row.description,
                uom=row.uom,
                qty_planned_today=planned_today,
                qty_weekly_total=weekly_total_qty,
                qty_weekly_used=weekly_used_qty,
                qty_weekly_remaining=weekly_remaining_qty,
                already_requested_this_week=weekly_used_qty,
                weekly_planned=weekly_total_qty,
                weekly_remaining=weekly_remaining_qty,
                qty_in_stock=float(row.qty_in_stock) if row.qty_in_stock is not None else 0.0,
            )
        )
    return items
