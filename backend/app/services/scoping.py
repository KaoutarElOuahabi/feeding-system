"""Line-access scoping for team leaders."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.users import UserLine


def assigned_line_ids(db: Session, user_id: int) -> set[int]:
    """The set of production-line ids a user is assigned to (their area)."""
    return set(db.scalars(select(UserLine.line_id).where(UserLine.user_id == user_id)).all())
