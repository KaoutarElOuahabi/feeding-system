"""Current-user endpoint."""

from fastapi import APIRouter, Depends

from app.core.security import get_current_user
from app.models.users import User
from app.schemas.user import UserRead

router = APIRouter(tags=["users"])


@router.get("/me", response_model=UserRead)
def read_me(current_user: User = Depends(get_current_user)) -> User:
    return current_user
