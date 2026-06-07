"""Part numbers for a production line (read)."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.master_data import PartNumber
from app.schemas.catalog import PartNumberRead

router = APIRouter(tags=["catalog"], dependencies=[Depends(get_current_user)])


@router.get("/part-numbers", response_model=list[PartNumberRead])
def list_part_numbers(
    line_id: int = Query(..., description="Production line id"),
    db: Session = Depends(get_db),
) -> list[PartNumber]:
    return list(
        db.scalars(
            select(PartNumber)
            .where(PartNumber.production_line_id == line_id)
            .order_by(PartNumber.part_number)
        ).all()
    )
