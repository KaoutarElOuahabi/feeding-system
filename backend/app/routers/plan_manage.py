"""Procurement/admin weekly-plan editor endpoints."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dates import week_start
from app.core.security import require_role
from app.models.master_data import DailyPlan, Material, PartNumber, ProductionLine
from app.models.users import User
from app.schemas.manage import (
    PlanManageCreate,
    PlanManageList,
    PlanManageRow,
    PlanManageUpdate,
)

require_admin = require_role("procurement", "admin")

router = APIRouter(prefix="/plan/manage", tags=["plan-manage"])


@router.get("", response_model=PlanManageList)
def list_plan(
    week: date | None = Query(default=None, description="Any date in target week"),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> PlanManageList:
    del current_user
    ref = week or datetime.now(UTC).date()
    start = week_start(ref)
    end = start + timedelta(days=6)

    rows = db.execute(
        select(
            DailyPlan.id,
            DailyPlan.plan_date,
            DailyPlan.production_line_id,
            ProductionLine.name.label("line_name"),
            DailyPlan.part_number_id,
            PartNumber.part_number,
            DailyPlan.material_code,
            Material.description,
            DailyPlan.qty_needed_today,
        )
        .join(ProductionLine, ProductionLine.id == DailyPlan.production_line_id)
        .outerjoin(PartNumber, PartNumber.id == DailyPlan.part_number_id)
        .outerjoin(Material, Material.material_code == DailyPlan.material_code)
        .where(DailyPlan.plan_date >= start, DailyPlan.plan_date < end)
        .order_by(
            ProductionLine.name,
            PartNumber.part_number,
            DailyPlan.material_code,
            DailyPlan.plan_date,
            DailyPlan.id,
        )
    ).all()

    return PlanManageList(
        week_start=start,
        week_end=end - timedelta(days=1),
        items=[
            PlanManageRow(
                id=row.id,
                plan_date=row.plan_date,
                line_id=row.production_line_id,
                line_name=row.line_name,
                part_number_id=row.part_number_id,
                part_number=row.part_number,
                material_code=row.material_code,
                description=row.description,
                qty_needed_today=float(row.qty_needed_today),
            )
            for row in rows
        ],
    )


@router.post("", response_model=PlanManageRow, status_code=status.HTTP_201_CREATED)
def create_plan(
    payload: PlanManageCreate,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> PlanManageRow:
    del current_user

    line = db.get(ProductionLine, payload.line_id)
    if line is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "line_id does not exist")
    part = db.get(PartNumber, payload.part_number_id)
    if part is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "part_number_id does not exist")
    if part.production_line_id != payload.line_id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "part_number_id does not belong to line_id",
        )
    material = db.get(Material, payload.material_code)
    if material is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "material_code does not exist")

    row = DailyPlan(
        plan_date=payload.plan_date,
        production_line_id=payload.line_id,
        part_number_id=payload.part_number_id,
        material_code=payload.material_code,
        qty_needed_today=Decimal(str(payload.qty_needed_today)),
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Plan row already exists for this line/PN/material/date",
        ) from exc
    db.refresh(row)

    return PlanManageRow(
        id=row.id,
        plan_date=row.plan_date,
        line_id=row.production_line_id,
        line_name=line.name,
        part_number_id=row.part_number_id,
        part_number=part.part_number,
        material_code=row.material_code,
        description=material.description,
        qty_needed_today=float(row.qty_needed_today),
    )


@router.patch("/{plan_id}", response_model=PlanManageRow)
def update_plan(
    plan_id: int,
    payload: PlanManageUpdate,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> PlanManageRow:
    del current_user
    row = db.get(DailyPlan, plan_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Plan row not found")

    row.qty_needed_today = Decimal(str(payload.qty_needed_today))
    db.commit()
    db.refresh(row)

    line_name = db.scalar(
        select(ProductionLine.name).where(ProductionLine.id == row.production_line_id)
    )
    part_number = db.scalar(
        select(PartNumber.part_number).where(PartNumber.id == row.part_number_id)
    )
    description = db.scalar(
        select(Material.description).where(Material.material_code == row.material_code)
    )

    return PlanManageRow(
        id=row.id,
        plan_date=row.plan_date,
        line_id=row.production_line_id,
        line_name=line_name or "",
        part_number_id=row.part_number_id,
        part_number=part_number,
        material_code=row.material_code,
        description=description,
        qty_needed_today=float(row.qty_needed_today),
    )


@router.delete("/{plan_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_plan(
    plan_id: int,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    del current_user
    row = db.get(DailyPlan, plan_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Plan row not found")
    db.delete(row)
    db.commit()
