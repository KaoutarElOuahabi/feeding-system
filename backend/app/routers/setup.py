"""One-time bootstrap endpoint.

Creates the very first admin account on a freshly deployed (empty) database so
the system can be brought online without terminal access to the host. It is
self-disabling: it only works while the ``users`` table is completely empty, so
it can never be used to add a second account or run twice.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import hash_password
from app.models.users import User, UserStatus

router = APIRouter(tags=["meta"])

# The bootstrap admin. Change the password right after first login.
_BOOTSTRAP_ADMIN = {
    "personnel_id": "1000",
    "full_name": "Admin",
    "role": "admin",
    "password": "Admin#1",
}


@router.post("/setup", status_code=status.HTTP_200_OK)
def setup(db: Session = Depends(get_db)) -> dict:
    """Create the initial admin user — only on a completely empty users table.

    Returns 200 once on success; 403 forever after (any existing user disables
    it), so it is safe to leave deployed and cannot be called twice.
    """
    user_count = db.scalar(select(func.count()).select_from(User))
    if user_count:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Setup has already been completed.",
        )

    db.add(
        User(
            personnel_id=_BOOTSTRAP_ADMIN["personnel_id"],
            full_name=_BOOTSTRAP_ADMIN["full_name"],
            role=_BOOTSTRAP_ADMIN["role"],
            status=UserStatus.ACTIVE,
            password_hash=hash_password(_BOOTSTRAP_ADMIN["password"]),
        )
    )
    db.commit()
    return {
        "message": "Admin user created. Log in and change the password.",
        "personnel_id": _BOOTSTRAP_ADMIN["personnel_id"],
        "role": _BOOTSTRAP_ADMIN["role"],
    }
