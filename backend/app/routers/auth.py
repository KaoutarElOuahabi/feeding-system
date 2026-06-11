"""Authentication endpoints: login and token refresh."""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.rate_limit import limiter
from app.core.security import (
    TOKEN_TYPE_REFRESH,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models.users import User, UserStatus
from app.schemas.auth import (
    LoginRequest,
    RefreshRequest,
    SignupRequest,
    SignupResponse,
    Token,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _issue_tokens(user: User) -> Token:
    return Token(
        access_token=create_access_token(user.id),
        refresh_token=create_refresh_token(user.id),
    )


@router.post("/signup", response_model=SignupResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit(settings.login_rate_limit)
def signup(
    request: Request, payload: SignupRequest, db: Session = Depends(get_db)
) -> SignupResponse:
    """Public self-registration. The account is created PENDING admin approval."""
    # `request` is required by slowapi's rate limiter.
    existing = db.scalar(select(User).where(User.personnel_id == payload.personnel_id))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this personnel ID already exists",
        )
    user = User(
        personnel_id=payload.personnel_id,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role=payload.role,
        status=UserStatus.PENDING,
    )
    db.add(user)
    db.commit()
    return SignupResponse(
        personnel_id=user.personnel_id,
        full_name=user.full_name,
        role=user.role,
        status=user.status,
        message="Account created. An administrator must approve it before you can sign in.",
    )


@router.post("/login", response_model=Token)
@limiter.limit(settings.login_rate_limit)
def login(request: Request, payload: LoginRequest, db: Session = Depends(get_db)) -> Token:
    # `request` is required by slowapi's rate limiter.
    user = db.scalar(select(User).where(User.personnel_id == payload.personnel_id))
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
