"""Demand headers (`requests`) and their lines (`request_lines`).

The request-line lifecycle (status lives on the line):
    SENT -> IN_PROGRESS -> DONE, or CANCELLED (only while still SENT).
"""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    false,
    func,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class RequestLineStatus(StrEnum):
    """Lifecycle of a request line: SENT -> IN_PROGRESS -> DONE, NO_STOCK, or CANCELLED.

    The warehouse scan is the proof of feeding: scanning HU boxes moves a line to
    IN_PROGRESS and accumulates qty_fed; the warehouse closes it with DONE. Team
    leader receipt confirmation (received_at) is optional and does not gate this.
    """

    SENT = "SENT"
    IN_PROGRESS = "IN_PROGRESS"
    DONE = "DONE"
    NO_STOCK = "NO_STOCK"
    CANCELLED = "CANCELLED"


class UnplannedStatus(StrEnum):
    """Procurement gate for an UNPLANNED request (only set when is_planned=False).

    An unplanned request is born PENDING and is invisible-to-feed: the warehouse
    cannot scan it until procurement APPROVES it (which starts its feeding timer),
    or it is REJECTED with a reason and greyed out. Planned requests never carry
    this field — they go straight to the warehouse queue.
    """

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


# Reasons procurement may give when rejecting an unplanned request (UI dropdown).
UNPLANNED_REJECT_REASONS = ("Not needed", "No stock", "Wrong request", "Other")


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
    # False when the chosen part number had no daily_plan entry for today on its
    # line: an "unplanned" request. It still feeds normally but is routed to the
    # warehouse's separate Unplanned view, never the planned board/queue.
    is_planned: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=true()
    )
    # Procurement gate for UNPLANNED requests (PENDING/APPROVED/REJECTED). NULL for
    # planned requests — they never need approval. See ``UnplannedStatus``.
    unplanned_status: Mapped[str | None] = mapped_column(String(15))
    # When procurement approved the unplanned request — the feeding timer starts here
    # (not at created_at), since the warehouse couldn't act on it before approval.
    approved_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Reason an unplanned request was rejected (one of UNPLANNED_REJECT_REASONS).
    rejected_reason: Mapped[str | None] = mapped_column(String(40))
    # Procurement user who approved/rejected (audit).
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    # Return-flow flag: True when this request was created as a material return.
    is_return: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
    # The original fed line this return request points back to (nullable for normal requests).
    source_request_line_id: Mapped[int | None] = mapped_column(
        ForeignKey("request_lines.id")
    )

    lines: Mapped[list["RequestLine"]] = relationship(
        back_populates="request",
        foreign_keys="RequestLine.request_id",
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
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)  # requested
    # How much the warehouse has actually fed so far (sum of this line's scans).
    # Tracked separately from the requested quantity — whole HU boxes may over- or
    # under-shoot the request; the warehouse uses judgment.
    qty_fed: Mapped[Decimal] = mapped_column(
        Numeric(14, 3), nullable=False, server_default=text("0")
    )
    # SENT | IN_PROGRESS | DONE | NO_STOCK | CANCELLED
    status: Mapped[str] = mapped_column(
        String(15), nullable=False, server_default=text("'SENT'")
    )
    # Warehouse shortage decision: set when WH confirms the material is not
    # available to feed and moves the line out of the active queue.
    no_stock_reason: Mapped[str | None] = mapped_column(String(200))
    no_stock_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    no_stock_at: Mapped[datetime | None] = mapped_column(DateTime)
    storage_unit: Mapped[str | None] = mapped_column(String(30))  # last bin scanned
    prepared_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    prepared_at: Mapped[datetime | None] = mapped_column(DateTime)
    received_at: Mapped[datetime | None] = mapped_column(DateTime)  # optional TL ack
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    request: Mapped["Request"] = relationship(
        back_populates="lines",
        foreign_keys=[request_id],
    )
    scans: Mapped[list["Scan"]] = relationship(
        back_populates="request_line",
        cascade="all, delete-orphan",
        order_by="Scan.id",
    )

    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        Index("idx_reqlines_status", "status"),
        Index("idx_reqlines_request", "request_id"),
    )


class Scan(Base):
    """One HU box scanned into a request line (proof of feeding).

    A request line can have many scans; each records the box (HU), how much it
    fed, the bin it came from, and who/when. Stock for that HU is reduced when
    the scan is recorded.

    Scans are never hard-deleted. A mis-scan is reversed with an *undo*, which
    sets ``voided`` (recording who/when), restores the HU's stock, and subtracts
    qty_scanned from the line's qty_fed. Only non-voided scans count as fed.
    """

    __tablename__ = "scans"

    id: Mapped[int] = mapped_column(primary_key=True)
    request_line_id: Mapped[int] = mapped_column(
        ForeignKey("request_lines.id", ondelete="CASCADE"), nullable=False
    )
    hu: Mapped[str] = mapped_column(String(40), nullable=False)  # box / storage-unit barcode
    qty_scanned: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    storage_bin: Mapped[str | None] = mapped_column(String(30))
    # Batch of the box fed, captured at scan time so traceability stays exact even
    # after stock is re-imported (no need to join back to the live stock table).
    batch: Mapped[str] = mapped_column(String(40), nullable=False, server_default=text("''"))
    scanned_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    scanned_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    # Soft-delete: a voided scan is an undone mis-scan. Kept for the audit trail.
    voided: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
    voided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    voided_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Edit audit: a scan's qty can be corrected in place; record who/when. The scan
    # row is kept (not deleted) and stock is adjusted by the delta on edit.
    edited_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    edited_at: Mapped[datetime | None] = mapped_column(DateTime)

    request_line: Mapped["RequestLine"] = relationship(back_populates="scans")

    __table_args__ = (Index("idx_scans_request_line", "request_line_id"),)
