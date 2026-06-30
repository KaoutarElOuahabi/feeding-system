"""Production lines (read)."""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.master_data import ProductionLine
from app.models.users import User
from app.schemas.catalog import ProductionLineRead
from app.services.scoping import assigned_line_ids

# Authenticated users of any role may read catalog data.
router = APIRouter(tags=["catalog"])


@router.get("/production-lines", response_model=list[ProductionLineRead])
def list_production_lines(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ProductionLine]:
    stmt = (
        select(ProductionLine)
        .where(ProductionLine.is_active.is_(True))
        .order_by(ProductionLine.name)
    )
    # Team leaders and preparers see only their assigned lines (their area);
    # other roles (warehouse, admin) see all active lines.
    if current_user.role in {"team_leader", "preparer"}:
        stmt = stmt.where(ProductionLine.id.in_(assigned_line_ids(db, current_user.id)))
    return list(db.scalars(stmt).all())
