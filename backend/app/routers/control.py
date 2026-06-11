"""Control / freeze list endpoints (admin + procurement).

The consumption-control view: materials at / near / over the weekly plan, with
freeze / unfreeze. Freezing blocks a material from team leaders entirely; an
unfrozen over-plan material stays requestable but is flagged here (the KPI).
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_role
from app.models.users import User
from app.schemas.control import ControlMaterialRow, FreezeSet
from app.services import control as control_service

require_control = require_role("admin", "procurement")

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
