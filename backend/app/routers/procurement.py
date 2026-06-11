"""Procurement-loop endpoints.

Team leaders raise requests for more than the weekly quantity; procurement users
(and admin) work the queue: accept (claim), then approve or reject. Approving adds
the quantity back to the PN+material weekly remaining automatically.
"""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_role
from app.models.procurement import ProcurementStatus
from app.models.users import User
from app.schemas.procurement import (
    ProcurementApprove,
    ProcurementRequestCreate,
    ProcurementRequestRead,
    ProcurementReject,
)
from app.services import procurement as procurement_service

require_team_leader = require_role("team_leader")
# Procurement works the queue; admin can act alongside them.
require_procurement = require_role("procurement", "admin")

router = APIRouter(prefix="/procurement-requests", tags=["procurement"])


@router.post(
    "", response_model=ProcurementRequestRead, status_code=status.HTTP_201_CREATED
)
def create_request(
    payload: ProcurementRequestCreate,
    current_user: User = Depends(require_team_leader),
    db: Session = Depends(get_db),
) -> ProcurementRequestRead:
    """Team leader: ask procurement for more of a PN+material (weekly limit reached)."""
    return procurement_service.create_procurement_request(db, current_user, payload)


@router.get("/mine", response_model=list[ProcurementRequestRead])
def list_mine(
    current_user: User = Depends(require_team_leader),
    db: Session = Depends(get_db),
) -> list[ProcurementRequestRead]:
    """Team leader: my own procurement requests and their status."""
    return procurement_service.list_my_procurement_requests(db, current_user)


@router.get("", response_model=list[ProcurementRequestRead])
def list_requests(
    status_filter: ProcurementStatus | None = None,
    current_user: User = Depends(require_procurement),
    db: Session = Depends(get_db),
) -> list[ProcurementRequestRead]:
    """Procurement/admin: the request queue (pending first), optionally filtered."""
    return procurement_service.list_procurement_requests(db, status_filter)


@router.post("/{request_id}/accept", response_model=ProcurementRequestRead)
def accept_request(
    request_id: int,
    current_user: User = Depends(require_procurement),
    db: Session = Depends(get_db),
) -> ProcurementRequestRead:
    """Claim a pending request — first procurement user to accept wins."""
    return procurement_service.accept_procurement_request(db, current_user, request_id)


@router.post("/{request_id}/approve", response_model=ProcurementRequestRead)
def approve_request(
    request_id: int,
    payload: ProcurementApprove,
    current_user: User = Depends(require_procurement),
    db: Session = Depends(get_db),
) -> ProcurementRequestRead:
    """Approve a quantity — added back to the PN+material weekly remaining."""
    return procurement_service.approve_procurement_request(
        db, current_user, request_id, payload
    )


@router.post("/{request_id}/reject", response_model=ProcurementRequestRead)
def reject_request(
    request_id: int,
    payload: ProcurementReject,
    current_user: User = Depends(require_procurement),
    db: Session = Depends(get_db),
) -> ProcurementRequestRead:
    """Reject the request with a reason — weekly remaining left untouched."""
    return procurement_service.reject_procurement_request(
        db, current_user, request_id, payload
    )
