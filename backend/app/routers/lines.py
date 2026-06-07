"""Production lines (read)."""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.master_data import ProductionLine
from app.schemas.catalog import ProductionLineRead

# Authenticated users of any role may read catalog data.
router = APIRouter(tags=["catalog"], dependencies=[Depends(get_current_user)])


@router.get("/production-lines", response_model=list[ProductionLineRead])
def list_production_lines(db: Session = Depends(get_db)) -> list[ProductionLine]:
    return list(
        db.scalars(
            select(ProductionLine)
            .where(ProductionLine.is_active.is_(True))
            .order_by(ProductionLine.name)
        ).all()
    )
