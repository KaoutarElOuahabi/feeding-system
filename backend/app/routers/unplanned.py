"""Procurement approval of unplanned requests (procurement + admin).

Unplanned requests are born PENDING and locked to the warehouse. Procurement
approves them (feeding starts) or rejects them with a reason. These live on the
existing Unplanned tab via role-based buttons — no new page.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_role
from app.models.users import User
from app.schemas.requests import RequestRead, UnplannedReject
from app.services import requests as request_service

require_procurement = require_role("procurement", "admin")

router = APIRouter(prefix="/unplanned-requests", tags=["unplanned"])


@router.patch("/{request_id}/approve", response_model=RequestRead)
def approve_unplanned(
    request_id: int,
    current_user: User = Depends(require_procurement),
    db: Session = Depends(get_db),
) -> RequestRead:
    """Approve a pending unplanned request — the warehouse can now feed it."""
    return request_service.approve_unplanned(db, current_user, request_id)


@router.patch("/{request_id}/reject", response_model=RequestRead)
def reject_unplanned(
    request_id: int,
    payload: UnplannedReject,
    current_user: User = Depends(require_procurement),
    db: Session = Depends(get_db),
) -> RequestRead:
    """Reject a pending unplanned request with a reason (greyed out for everyone)."""
    return request_service.reject_unplanned(db, current_user, request_id, payload.reason)
