"""User accounts (login = Personnel ID + password). Maps the `users` table."""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    func,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    personnel_id: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    # Hash only — never the plaintext password (Argon2id, set in the auth phase).
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    # 'team_leader' | 'logistics' | 'admin'
    role: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'team_leader'")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=true()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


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
