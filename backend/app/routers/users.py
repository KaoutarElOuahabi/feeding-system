"""Current-user endpoint."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Response, status

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.users import User
from app.schemas.user import UserRead
from sqlalchemy.orm import Session

router = APIRouter(tags=["users"])
PRESENCE_SESSION_GAP = timedelta(minutes=5)


@router.get("/me", response_model=UserRead)
def read_me(current_user: User = Depends(get_current_user)) -> User:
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
