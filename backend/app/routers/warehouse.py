"""Warehouse/logistics endpoints (logistics role only)."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_role
from app.models.requests import RequestLineStatus
from app.models.users import User
from app.schemas.warehouse import ScanRequest, ScanResult, WarehouseQueueItem
from app.services import warehouse as warehouse_service

require_logistics = require_role("logistics")

router = APIRouter(prefix="/warehouse", tags=["warehouse"])


@router.get("/queue", response_model=list[WarehouseQueueItem])
def get_queue(
    line_id: int | None = None,
    status: RequestLineStatus = RequestLineStatus.SENT,
    current_user: User = Depends(require_logistics),
    db: Session = Depends(get_db),
) -> list[WarehouseQueueItem]:
    return warehouse_service.get_queue(db, line_id, status)


@router.post("/scan", response_model=ScanResult)
def scan(
    payload: ScanRequest,
    current_user: User = Depends(require_logistics),
    db: Session = Depends(get_db),
) -> ScanResult:
    return warehouse_service.scan_material(
        db, current_user, payload.material_code, payload.storage_unit
    )
