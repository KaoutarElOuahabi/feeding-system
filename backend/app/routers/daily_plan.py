"""Today's daily plan for a production line (read).

For each material planned for today on the given line, reports how much is
needed, how much has already been requested today, and how much remains.
"""

from datetime import UTC, datetime, time, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.master_data import DailyPlan
from app.models.requests import Request, RequestLine, RequestLineStatus
from app.schemas.catalog import DailyPlanItemRead

router = APIRouter(tags=["catalog"], dependencies=[Depends(get_current_user)])


@router.get("/daily-plan/today", response_model=list[DailyPlanItemRead])
def daily_plan_today(
    line_id: int = Query(..., description="Production line id"),
    db: Session = Depends(get_db),
) -> list[DailyPlanItemRead]:
    # "Today" is the UTC calendar day, matching how request timestamps are stored
    # (naive UTC). A half-open [start, next-day) range keeps this portable — no
    # dialect-specific DATE() function.
    today = datetime.now(UTC).date()
    day_start = datetime.combine(today, time.min)
    day_end = day_start + timedelta(days=1)

    # How much of each material has already been requested today on this line.
    # Cancelled lines don't count — cancelling frees the allowance back up.
    requested = (
        select(
            RequestLine.material_code.label("material_code"),
            func.sum(RequestLine.quantity).label("qty_requested"),
        )
        .join(Request, Request.id == RequestLine.request_id)
        .where(
            Request.production_line_id == line_id,
            Request.created_at >= day_start,
            Request.created_at < day_end,
            RequestLine.status != RequestLineStatus.CANCELLED,
        )
        .group_by(RequestLine.material_code)
        .subquery()
    )

    rows = db.execute(
        select(
            DailyPlan.material_code,
            DailyPlan.qty_needed_today,
            requested.c.qty_requested,
        )
        .outerjoin(requested, requested.c.material_code == DailyPlan.material_code)
        .where(
            DailyPlan.plan_date == today,
            DailyPlan.production_line_id == line_id,
        )
        .order_by(DailyPlan.material_code)
    ).all()

    items: list[DailyPlanItemRead] = []
    for row in rows:
        needed = float(row.qty_needed_today)
        requested_today = float(row.qty_requested) if row.qty_requested is not None else 0.0
        items.append(
            DailyPlanItemRead(
                material_code=row.material_code,
                qty_needed_today=needed,
                qty_requested_today=requested_today,
                qty_remaining=max(needed - requested_today, 0.0),
            )
        )
    return items
