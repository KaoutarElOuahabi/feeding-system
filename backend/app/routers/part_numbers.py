"""Part numbers for a production line, and a PN's materials with weekly plan (read)."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.master_data import PartNumber
from app.models.users import User
from app.schemas.catalog import PartMaterialPlanRead, PartNumberRead
from app.services import planning
from app.services.scoping import assigned_line_ids

router = APIRouter(tags=["catalog"])


@router.get("/part-numbers", response_model=list[PartNumberRead])
def list_part_numbers(
    line_id: int = Query(..., description="Production line id"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[PartNumber]:
    return list(
        db.scalars(
            select(PartNumber)
            .where(PartNumber.production_line_id == line_id)
            .order_by(PartNumber.part_number)
        ).all()
    )


@router.get(
    "/part-numbers/{part_number_id}/materials",
    response_model=list[PartMaterialPlanRead],
)
def list_part_number_materials(
    part_number_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[PartMaterialPlanRead]:
    """The PN's materials with their weekly quantity picture (no stock).

    Team leaders may only read part numbers on a line they're assigned to.
    """
    part = db.get(PartNumber, part_number_id)
    if part is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Part number not found")

    if current_user.role == "team_leader":
        if part.production_line_id not in assigned_line_ids(db, current_user.id):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "This part number is not on one of your lines"
            )

    return [
        PartMaterialPlanRead(
            material_code=p.material_code,
            description=p.description,
            uom=p.uom,
            qty_planned_today=p.qty_planned_today,
            qty_weekly_total=p.qty_weekly_total,
            qty_weekly_used=p.qty_weekly_used,
            qty_weekly_fed=p.qty_weekly_fed,
            qty_weekly_remaining=p.qty_weekly_remaining,
        )
        for p in planning.part_material_plan(db, part_number_id)
    ]
