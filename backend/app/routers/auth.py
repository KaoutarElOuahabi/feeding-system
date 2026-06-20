"""Authentication endpoints: login and token refresh."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.rate_limit import limiter
from app.core.security import (
    TOKEN_TYPE_REFRESH,
    create_access_token,
    create_refresh_token,
    decode_token,
    verify_password,
)
from app.models.users import User, UserStatus
from app.schemas.auth import LoginRequest, RefreshRequest, Token

router = APIRouter(prefix="/auth", tags=["auth"])


def _issue_tokens(user: User) -> Token:
    return Token(
        access_token=create_access_token(user.id),
        refresh_token=create_refresh_token(user.id),
    )


@router.post("/signup", status_code=status.HTTP_404_NOT_FOUND)
@limiter.limit(settings.login_rate_limit)
def signup(request: Request) -> None:
    """Self-signup is disabled in V1; admins create users directly."""
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")


@router.post("/login", response_model=Token)
@limiter.limit(settings.login_rate_limit)
def login(request: Request, payload: LoginRequest, db: Session = Depends(get_db)) -> Token:
    # `request` is required by slowapi's rate limiter.
    identifier = " ".join(payload.personnel_id.split())
    identifier_lc = identifier.lower()
    candidates = list(
        db.scalars(
            select(User).where(
                or_(
                    func.lower(User.personnel_id) == identifier_lc,
                    func.lower(User.full_name) == identifier_lc,
                )
            )
        ).all()
    )
    user = next((u for u in candidates if u.personnel_id.lower() == identifier_lc), None)
    if user is None and len(candidates) == 1:
        user = candidates[0]

    # A single generic message for unknown user / wrong password avoids leaking
    # which part was wrong. Account-state messages below are only reachable once
    # the password is correct, so they don't reveal that an ID exists.
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect personnel ID or password",
        )
    if user.status == UserStatus.PENDING:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is pending admin approval.",
        )
    if user.status == UserStatus.REJECTED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account request was not approved. Please contact an administrator.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been deactivated. Please contact an administrator.",
        )

    now = datetime.now(UTC).replace(tzinfo=None)
    user.last_login_at = now
    user.last_seen_at = now
    user.session_started_at = now
    db.commit()

    return _issue_tokens(user)


@router.post("/refresh", response_model=Token)
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)) -> Token:
    token_payload = decode_token(payload.refresh_token, TOKEN_TYPE_REFRESH)
    user = db.get(User, int(token_payload["sub"]))
    if user is None or not user.is_active or user.status != UserStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
        )
    # Rotate both tokens on refresh.
    return _issue_tokens(user)
