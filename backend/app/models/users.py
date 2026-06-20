"""User accounts (login = Personnel ID + password). Maps the `users` table."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    func,
    text,
    false,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class UserStatus(StrEnum):
    """Signup approval lifecycle.

    PENDING  — signed up, awaiting admin approval (cannot log in).
    ACTIVE   — approved (or created directly by admin); may log in.
    REJECTED — signup turned down (cannot log in).

    Independent of ``is_active``, the separate activate/deactivate switch: an
    ACTIVE account can still be deactivated by an admin. Login requires
    status == ACTIVE *and* is_active.
    """

    PENDING = "pending"
    ACTIVE = "active"
    REJECTED = "rejected"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    personnel_id: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    # Hash only — never the plaintext password (Argon2id, set in the auth phase).
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    # 'team_leader' | 'logistics' | 'procurement' | 'planner' | 'manager' | 'admin'
    role: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'team_leader'")
    )
    # Signup approval state — see UserStatus. Defaults to active so directly
    # created / seeded users (and all rows before Stage D) can log in.
    status: Mapped[str] = mapped_column(
        String(15), nullable=False, default=UserStatus.ACTIVE, server_default=text("'active'")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=true()
    )
    # Newly created/reset accounts must set a personal password before using the app.
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false(), default=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    # Successful login timestamp (UTC).
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Heartbeat updated by the frontend while a user is active in the app.
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Start of the currently active app session.
    session_started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class UserLine(Base):
    """Which production lines a team leader is assigned to (their area).

    A team leader sees only their assigned lines in the request flow.
    """

    __tablename__ = "user_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    line_id: Mapped[int] = mapped_column(
        ForeignKey("production_lines.id"), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("user_id", "line_id", name="uq_user_lines_user_line"),
    )
