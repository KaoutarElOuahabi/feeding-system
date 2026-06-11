"""Procurement requests — the control loop for exceeding the weekly quantity.

When a (part_number, material) has hit its weekly remaining of 0, the team leader
raises a ``procurement_request`` asking for more. Procurement users see the pending
queue; the first to *accept* claims it (``accepted_by``), then either approves a
quantity (which is added back to that PN+material's weekly remaining via a
``WeeklyAdjustment`` for the same ISO week) or rejects it with a reason.

Lifecycle (status):  PENDING -> APPROVED | REJECTED  (never hard-deleted).
"""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ProcurementStatus(StrEnum):
    """Lifecycle of a procurement request: PENDING -> APPROVED | REJECTED."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class ProcurementRequest(Base):
    """A team leader's request for more than the weekly quantity, decided by procurement.

    Keyed to a (part_number, material) for a specific ISO week so an approval lands
    on exactly the weekly bucket the request was raised against — the approved
    quantity becomes a positive ``WeeklyAdjustment.manual_adjustment`` that lifts
    that PN+material's weekly remaining back above 0.
    """

    __tablename__ = "procurement_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    production_line_id: Mapped[int] = mapped_column(
        ForeignKey("production_lines.id"), nullable=False
    )
    part_number_id: Mapped[int] = mapped_column(
        ForeignKey("part_numbers.id"), nullable=False
    )
    material_code: Mapped[str] = mapped_column(
        ForeignKey("materials.material_code"), nullable=False
    )
    # ISO-week Monday the request belongs to — the approval applies to this week's
    # WeeklyAdjustment bucket (weekly allowances reset each Monday).
    week_start: Mapped[date] = mapped_column(Date, nullable=False)
    qty_requested: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    qty_approved: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    status: Mapped[str] = mapped_column(
        String(15), nullable=False, server_default=text("'PENDING'")
    )
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    # The procurement user who claimed it (first to accept wins). Until then null.
    accepted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    requester_comment: Mapped[str | None] = mapped_column(Text)
    procurement_comment: Mapped[str | None] = mapped_column(Text)  # reason / note back
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)  # approve/reject time

    __table_args__ = (
        Index("idx_proc_requests_status", "status"),
        Index("idx_proc_requests_requested_by", "requested_by"),
    )
