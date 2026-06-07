"""Demand headers (`requests`) and their lines (`request_lines`).

The request-line lifecycle (status lives on the line):
    SENT -> IN_PROGRESS -> CONFIRMED, or CANCELLED (only while still SENT).
"""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class RequestLineStatus(StrEnum):
    """Lifecycle of a request line: SENT -> IN_PROGRESS -> CONFIRMED, or CANCELLED."""

    SENT = "SENT"
    IN_PROGRESS = "IN_PROGRESS"
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"


class Request(Base):
    __tablename__ = "requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    production_line_id: Mapped[int] = mapped_column(
        ForeignKey("production_lines.id"), nullable=False
    )
    part_number_id: Mapped[int | None] = mapped_column(ForeignKey("part_numbers.id"))
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    note: Mapped[str | None] = mapped_column(Text)

    lines: Mapped[list["RequestLine"]] = relationship(
        back_populates="request",
        cascade="all, delete-orphan",
        order_by="RequestLine.id",
    )


class RequestLine(Base):
    __tablename__ = "request_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(
        ForeignKey("requests.id", ondelete="CASCADE"), nullable=False
    )
    material_code: Mapped[str] = mapped_column(
        ForeignKey("materials.material_code"), nullable=False
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    # SENT | IN_PROGRESS | CONFIRMED | CANCELLED
    status: Mapped[str] = mapped_column(
        String(15), nullable=False, server_default=text("'SENT'")
    )
    storage_unit: Mapped[str | None] = mapped_column(String(30))  # scanned by warehouse
    prepared_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    prepared_at: Mapped[datetime | None] = mapped_column(DateTime)
    received_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    request: Mapped["Request"] = relationship(back_populates="lines")

    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        Index("idx_reqlines_status", "status"),
        Index("idx_reqlines_request", "request_id"),
    )
