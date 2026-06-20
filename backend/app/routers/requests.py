"""Production-side request endpoints (team_leader only)."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_role
from app.models.requests import RequestLineStatus
from app.models.users import User
from app.schemas.requests import (
    RequestCreate,
    RequestLineRead,
    RequestRead,
    ReturnRequestCreate,
)
from app.services import requests as request_service

# Reuse a single dependency instance; it enforces the role AND yields the user.
require_team_leader = require_role("team_leader")

router = APIRouter(tags=["requests"])


@router.post("/requests", response_model=RequestRead, status_code=status.HTTP_201_CREATED)
def create_request(
    payload: RequestCreate,
    current_user: User = Depends(require_team_leader),
    db: Session = Depends(get_db),
) -> RequestRead:
    return request_service.create_request(db, current_user, payload)


@router.get("/requests/mine", response_model=list[RequestRead])
def list_my_requests(
    status: RequestLineStatus | None = None,
    current_user: User = Depends(require_team_leader),
    db: Session = Depends(get_db),
) -> list[RequestRead]:
    return request_service.get_user_requests(db, current_user, status)


@router.patch("/request-lines/{line_id}/cancel", response_model=RequestLineRead)
def cancel_request_line(
    line_id: int,
    current_user: User = Depends(require_team_leader),
    db: Session = Depends(get_db),
) -> RequestLineRead:
    return request_service.cancel_request_line(db, current_user, line_id)


@router.patch("/request-lines/{line_id}/receive", response_model=RequestLineRead)
def receive_request_line(
    line_id: int,
    current_user: User = Depends(require_team_leader),
    db: Session = Depends(get_db),
) -> RequestLineRead:
    return request_service.receive_request_line(db, current_user, line_id)


@router.post(
    "/requests/{request_line_id}/return",
    response_model=RequestRead,
    status_code=status.HTTP_201_CREATED,
)
def create_return_request(
    request_line_id: int,
    payload: ReturnRequestCreate,
    current_user: User = Depends(require_team_leader),
    db: Session = Depends(get_db),
) -> RequestRead:
    return request_service.create_return_request(
        db,
        request_line_id=request_line_id,
        qty_to_return=payload.qty_to_return,
        cause=payload.cause,
        note=payload.note,
        user_id=current_user.id,
    )
