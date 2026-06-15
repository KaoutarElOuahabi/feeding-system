"""Part numbers for a production line, and a PN's materials with weekly plan (read)."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dates import plan_week_range
from app.core.security import get_current_user
from app.models.master_data import Bom, DailyPlan, Material, PartNumber
from app.models.users import User
from app.schemas.catalog import BomMaterialRead, PartMaterialPlanRead, PartNumberRead
from app.services import planning
from app.services.scoping import assigned_line_ids

router = APIRouter(tags=["catalog"])


@router.get("/part-numbers", response_model=list[PartNumberRead])
def list_part_numbers(
    line_id: int = Query(..., description="Production line id"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[PartNumberRead]:
    """The line's part numbers, each flagged whether it's planned for the active week.

    ``planned_today`` lets the New Request screen split PNs into "Planned this week"
    and "Not in this week's plan" groups.
    """
    parts = list(
        db.scalars(
            select(PartNumber)
            .where(PartNumber.production_line_id == line_id)
            .order_by(PartNumber.part_number)
        ).all()
    )
    today = datetime.now(UTC).date()
    plan_start, plan_end = plan_week_range(today)
    planned_pn_ids = set(
        db.scalars(
            select(DailyPlan.part_number_id)
            .where(
                DailyPlan.production_line_id == line_id,
                DailyPlan.plan_date >= plan_start,
                DailyPlan.plan_date < plan_end,
            )
            .distinct()
        ).all()
    )
    return [
        PartNumberRead(
            id=p.id,
            part_number=p.part_number,
            production_line_id=p.production_line_id,
            description=p.description,
            planned_today=p.id in planned_pn_ids,
        )
        for p in parts
    ]


@router.get(
    "/part-numbers/{part_number_id}/bom-materials",
    response_model=list[BomMaterialRead],
)
def list_part_number_bom_materials(
    part_number_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BomMaterialRead]:
    """The PN's full BOM materials, for building an UNPLANNED request.

    No plan/stock figures — used when the chosen PN isn't planned this week, so the
    team leader picks straight from the BOM.
    """
    part = db.get(PartNumber, part_number_id)
    if part is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Part number not found")
    if current_user.role == "team_leader":
        if part.production_line_id not in assigned_line_ids(db, current_user.id):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "This part number is not on one of your lines"
            )

    rows = db.execute(
        select(Bom.material_code, Material.description, Material.uom)
        .outerjoin(Material, Material.material_code == Bom.material_code)
        .where(Bom.part_number_id == part_number_id)
        .order_by(Bom.material_code)
    ).all()
    # Freeze is absolute (blocks unplanned requests too); surface it so the BOM list
    # can grey out blocked materials. Caps don't apply to unplanned requests.
    figures = planning.weekly_figures(db, part_number_id)
    return [
        BomMaterialRead(
            material_code=code,
            description=desc,
            uom=uom,
            frozen=bool(figures[code].frozen) if code in figures else False,
            cap_qty=figures[code].cap_qty if code in figures else None,
            qty_weekly_remaining=figures[code].qty_weekly_remaining if code in figures else 0.0,
            qty_weekly_used=figures[code].qty_weekly_used if code in figures else 0.0,
        )
        for code, desc, uom in rows
    ]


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
            frozen=p.frozen,
            cap_qty=p.cap_qty,
        )
        for p in planning.part_material_plan(db, part_number_id)
    ]
