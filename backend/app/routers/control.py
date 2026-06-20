"""Control / freeze list endpoints (admin + procurement).

The consumption-control view: materials at / near / over the weekly plan, with
freeze / unfreeze. Freezing blocks a material from team leaders entirely; an
unfrozen over-plan material stays requestable but is flagged here (the KPI).
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_role
from app.models.users import User
from app.schemas.control import (
    ControlMaterialRow,
    FreezeSet,
    MaterialFreezeSet,
    MaterialSearchRow,
    MaterialUsage,
)
from app.services import control as control_service

require_control = require_role("admin", "procurement")
# Freeze-by-material ownership is procurement (admin keeps fallback access).
require_freeze = require_role("admin", "procurement")

router = APIRouter(prefix="/control", tags=["control"])


@router.get("/materials", response_model=list[ControlMaterialRow])
def list_control_materials(
    current_user: User = Depends(require_control),
    db: Session = Depends(get_db),
) -> list[ControlMaterialRow]:
    """Materials at / near / over the weekly plan (or frozen), most urgent first."""
    return control_service.control_list(db)


@router.post("/freeze", response_model=ControlMaterialRow)
def set_freeze(
    payload: FreezeSet,
    current_user: User = Depends(require_control),
    db: Session = Depends(get_db),
) -> ControlMaterialRow:
    """Freeze (block from team leaders) or unfreeze a PN+material this week."""
    return control_service.set_freeze(db, current_user, payload)


# --- Freeze-by-material (V1 Step 7): procurement (+ admin fallback) ---------
@router.get("/material-search", response_model=list[MaterialSearchRow])
def material_search(
    q: str = Query(..., min_length=1, description="Material code or description"),
    current_user: User = Depends(require_freeze),
    db: Session = Depends(get_db),
) -> list[MaterialSearchRow]:
    """Search raw materials (those used in some BOM) for the freeze-by-material picker."""
    return control_service.search_materials(db, q)


@router.get("/material-usage", response_model=MaterialUsage)
def material_usage(
    material_code: str = Query(..., min_length=1),
    current_user: User = Depends(require_freeze),
    db: Session = Depends(get_db),
) -> MaterialUsage:
    """Every line/PN whose BOM uses the material, with its current freeze state."""
    return control_service.material_usage(db, material_code)


@router.post("/material-freeze", response_model=MaterialUsage)
def material_freeze(
    payload: MaterialFreezeSet,
    current_user: User = Depends(require_freeze),
    db: Session = Depends(get_db),
) -> MaterialUsage:
    """Freeze/unfreeze a material everywhere it's used (or on one PN); returns the
    refreshed usage."""
    return control_service.freeze_material(db, current_user, payload)
