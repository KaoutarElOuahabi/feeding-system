"""Current-user endpoint."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.core.database import get_db
from app.core.security import (
    get_current_user,
    get_current_user_for_password_change,
    hash_password,
    verify_password,
)
from app.models.users import User
from app.schemas.user import ChangePasswordRequest, UserRead
from sqlalchemy.orm import Session

router = APIRouter(tags=["users"])
PRESENCE_SESSION_GAP = timedelta(minutes=5)


@router.get("/me", response_model=UserRead)
def read_me(current_user: User = Depends(get_current_user_for_password_change)) -> User:
    return current_user


@router.post("/me/presence", status_code=status.HTTP_204_NO_CONTENT)
def touch_presence(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    now = datetime.now(UTC).replace(tzinfo=None)
    if current_user.last_seen_at is None or (now - current_user.last_seen_at) > PRESENCE_SESSION_GAP:
        current_user.session_started_at = now
    current_user.last_seen_at = now
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/me/change-password", response_model=UserRead)
def change_password(
    payload: ChangePasswordRequest,
    current_user: User = Depends(get_current_user_for_password_change),
    db: Session = Depends(get_db),
) -> User:
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    if payload.current_password == payload.new_password:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "New password must be different from current password",
        )

    current_user.password_hash = hash_password(payload.new_password)
    current_user.must_change_password = False
    now = datetime.now(UTC).replace(tzinfo=None)
    current_user.last_seen_at = now
    current_user.session_started_at = now
    db.commit()
    db.refresh(current_user)
    return current_user
