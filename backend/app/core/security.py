"""Authentication primitives: Argon2id hashing, JWT tokens, and auth dependencies.

This module is fully database-agnostic — it only uses the ORM `User` model and a
SQLAlchemy `Session`, never raw dialect-specific SQL — so it works unchanged on
SQLite now and SQL Server later.
"""

from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.models.users import User, UserStatus

# Token-type claim values — used to keep refresh tokens from being accepted as
# access tokens and vice versa.
TOKEN_TYPE_ACCESS = "access"
TOKEN_TYPE_REFRESH = "refresh"

# Argon2id is argon2-cffi's default type.
_password_hasher = PasswordHasher()

# tokenUrl is used by the OpenAPI docs only; tokens are sent as `Authorization:
# Bearer <token>`. Missing/blank credentials yield 401.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="auth/login")

credentials_exception = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Could not validate credentials",
    headers={"WWW-Authenticate": "Bearer"},
)


# --- Password hashing -------------------------------------------------------
def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Return True iff the password matches the stored Argon2 hash."""
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


# --- JWT --------------------------------------------------------------------
def _create_token(subject: str | int, token_type: str, expires_delta: timedelta) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(subject),
        "type": token_type,
        "iat": now,
        "exp": now + expires_delta,
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def create_access_token(subject: str | int, expires_delta: timedelta | None = None) -> str:
    return _create_token(
        subject,
        TOKEN_TYPE_ACCESS,
        expires_delta or timedelta(minutes=settings.access_token_expire_minutes),
    )


def create_refresh_token(subject: str | int, expires_delta: timedelta | None = None) -> str:
    return _create_token(
        subject,
        TOKEN_TYPE_REFRESH,
        expires_delta or timedelta(days=settings.refresh_token_expire_days),
    )


def decode_token(token: str, expected_type: str) -> dict:
    """Decode and validate a JWT, enforcing the expected token type.

    Raises the standard 401 credentials_exception on any failure (bad
    signature, expired, wrong type, malformed).
    """
    try:
        payload = jwt.decode(
            token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm]
        )
    except jwt.PyJWTError as exc:
        raise credentials_exception from exc

    if payload.get("type") != expected_type:
        raise credentials_exception
    return payload


# --- Dependencies -----------------------------------------------------------
def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    payload = decode_token(token, TOKEN_TYPE_ACCESS)
    subject = payload.get("sub")
    if subject is None:
        raise credentials_exception

    user = db.get(User, int(subject))
    # Reject tokens for deactivated or not-yet-approved/rejected accounts.
    if user is None or not user.is_active or user.status != UserStatus.ACTIVE:
        raise credentials_exception
    if user.must_change_password:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password change required",
        )
    return user


def get_current_user_for_password_change(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    payload = decode_token(token, TOKEN_TYPE_ACCESS)
    subject = payload.get("sub")
    if subject is None:
        raise credentials_exception

    user = db.get(User, int(subject))
    if user is None or not user.is_active or user.status != UserStatus.ACTIVE:
        raise credentials_exception
    return user


def require_role(*roles: str):
    """Dependency factory: allow only users whose role is in `roles`.

    Roles are matched exactly (admin is NOT an implicit superuser). To allow
    admin alongside another role, list both, e.g. require_role("logistics", "admin").
    """

    def role_checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions for this resource",
            )
        return current_user

    return role_checker
