"""Admin endpoints: assign lines to team leaders, freeze/release weekly quantity.

Minimal for Stage A. The full admin UI (Stage D) and the procurement role
(Stage C) build on these. All routes require the admin role for now.
"""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dates import week_start
from app.core.security import require_role
from app.models.master_data import PartNumber, ProductionLine, WeeklyAdjustment
from app.models.users import User, UserLine
from app.schemas.admin import (
    UserLinesUpdate,
    WeeklyAdjustmentRead,
    WeeklyAdjustmentSet,
)
from app.schemas.catalog import ProductionLineRead
from app.services import planning

require_admin = require_role("admin")

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/users/{user_id}/lines", response_model=list[ProductionLineRead])
def get_user_lines(user_id: int, db: Session = Depends(get_db)) -> list[ProductionLine]:
    if db.get(User, user_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return list(
        db.scalars(
            select(ProductionLine)
            .join(UserLine, UserLine.line_id == ProductionLine.id)
            .where(UserLine.user_id == user_id)
            .order_by(ProductionLine.name)
        ).all()
    )


@router.put("/users/{user_id}/lines", response_model=list[ProductionLineRead])
def set_user_lines(
    user_id: int, payload: UserLinesUpdate, db: Session = Depends(get_db)
) -> list[ProductionLine]:
    if db.get(User, user_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")

    line_ids = set(payload.line_ids)
    if line_ids:
        existing = set(
            db.scalars(
                select(ProductionLine.id).where(ProductionLine.id.in_(line_ids))
            ).all()
        )
        missing = sorted(line_ids - existing)
        if missing:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Unknown production line ids: {missing}",
            )

    # Replace the assignment set wholesale.
    db.execute(delete(UserLine).where(UserLine.user_id == user_id))
    for line_id in line_ids:
        db.add(UserLine(user_id=user_id, line_id=line_id))
    db.commit()
    return get_user_lines(user_id, db)


@router.post("/weekly-adjustment", response_model=WeeklyAdjustmentRead)
def set_weekly_adjustment(
    payload: WeeklyAdjustmentSet,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> WeeklyAdjustmentRead:
    """Freeze (frozen=True) or release (manual_adjustment>0) a PN+material this week."""
    part = db.get(PartNumber, payload.part_number_id)
    if part is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Part number not found")

    wk = week_start(datetime.now(UTC).date())
    row = db.scalar(
        select(WeeklyAdjustment).where(
            WeeklyAdjustment.week_start == wk,
            WeeklyAdjustment.part_number_id == payload.part_number_id,
            WeeklyAdjustment.material_code == payload.material_code,
        )
    )
    if row is None:
        row = WeeklyAdjustment(
            week_start=wk,
            part_number_id=payload.part_number_id,
            material_code=payload.material_code,
        )
        db.add(row)
    row.manual_adjustment = payload.manual_adjustment
    row.frozen = payload.frozen
    row.comment = payload.comment
    row.set_by = current_user.id
    db.commit()

    remaining = planning.weekly_remaining_by_pn_material(db, payload.part_number_id)
    return WeeklyAdjustmentRead(
        part_number_id=payload.part_number_id,
        material_code=payload.material_code,
        manual_adjustment=payload.manual_adjustment,
        frozen=payload.frozen,
        comment=payload.comment,
        qty_weekly_remaining=remaining.get(payload.material_code, 0.0),
    )
