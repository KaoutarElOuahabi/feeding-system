"""User accounts (login = Personnel ID + password). Maps the `users` table."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, func, text, true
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
