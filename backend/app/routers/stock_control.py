"""Stock Control endpoints (procurement + admin).

Block a material or cap its weekly quantity — on a single part number or on every
part number that uses it. Restrictions apply to the current week and reset with
the next plan import. Backed by the existing ``weekly_adjustments`` table.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_role
from app.models.users import User
from app.schemas.control import MaterialSearchRow
from app.schemas.stock_control import (
    RestrictionCreate,
    RestrictionRemove,
    RestrictionRow,
    RestrictionTarget,
)
from app.services import control as control_service
from app.services import stock_control as service

require_admin = require_role("procurement", "admin")

router = APIRouter(prefix="/stock-control", tags=["stock-control"])


@router.get("/restrictions", response_model=list[RestrictionRow])
def list_restrictions(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[RestrictionRow]:
    """Active restrictions this week (blocked / capped materials)."""
    return service.list_restrictions(db)


@router.get("/material-search", response_model=list[MaterialSearchRow])
def material_search(
    q: str = Query(..., min_length=1, description="Material code or description"),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[MaterialSearchRow]:
    """Search raw materials (used in some BOM) for the add-restriction picker."""
    return control_service.search_materials(db, q)


@router.get("/material-targets", response_model=RestrictionTarget)
def material_targets(
    material_code: str = Query(..., min_length=1),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> RestrictionTarget:
    """The part numbers that use a material (to pick a PN or 'All PNs')."""
    return service.material_targets(db, material_code)


@router.post("/restrictions", response_model=list[RestrictionRow])
def add_restriction(
    payload: RestrictionCreate,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[RestrictionRow]:
    """Block a material or cap its weekly quantity; returns the refreshed list."""
    return service.set_restriction(db, current_user, payload)


@router.post("/restrictions/remove", response_model=list[RestrictionRow])
def remove_restriction(
    payload: RestrictionRemove,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[RestrictionRow]:
    """Lift a restriction instantly; returns the refreshed list."""
    return service.remove_restriction(
        db, current_user, payload.material_code, payload.part_number_id
    )
