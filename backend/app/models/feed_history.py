"""Permanent, frozen record of completed feeds (`feed_history`).

This table is the immutable book of what was physically fed. When a request line
is closed (Mark done), one row is written per non-voided scan on that line — each
freezing the box exactly as fed: material, batch, HU, quantity, the line/PN it
went to, who fed it and when.

It is deliberately **separate from the live stock table** and is NEVER touched by
the LT10 or plan imports (those only rewrite ``stock`` / ``materials`` / ``daily_plan``
/ ``part_numbers`` / ``production_lines`` / ``bom``). Re-importing a fresh LT10 wipes
and reloads the live snapshot; this history must survive that untouched.

Every label (line name, part number, material description, who fed) is stored as a
denormalised snapshot string so the record stays readable even if the master data
it referenced is later changed or removed.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Index, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class FeedHistory(Base):
    __tablename__ = "feed_history"

    id: Mapped[int] = mapped_column(primary_key=True)

    # The day the box was physically fed (date of the scan) — the axis history is
    # filed under ("frozen by date").
    feed_date: Mapped[date] = mapped_column(Date, nullable=False)

    # --- what was fed (frozen) ---
    material_code: Mapped[str] = mapped_column(String(40), nullable=False)
    material_desc: Mapped[str | None] = mapped_column(String(200))
    batch: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    hu: Mapped[str] = mapped_column(String(40), nullable=False)
    qty: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    uom: Mapped[str | None] = mapped_column(String(10))

    # --- where it went (frozen labels + reference ids) ---
    production_line_id: Mapped[int | None] = mapped_column(ForeignKey("production_lines.id"))
    production_line: Mapped[str | None] = mapped_column(String(120))  # name snapshot
    part_number_id: Mapped[int | None] = mapped_column(ForeignKey("part_numbers.id"))
    part_number: Mapped[str | None] = mapped_column(String(40))  # PN snapshot

    # --- who fed it / when (frozen) ---
    fed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    fed_by_name: Mapped[str | None] = mapped_column(String(120))
    fed_by_personnel_id: Mapped[str | None] = mapped_column(String(20))
    fed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    # --- traceability back to the live tables (not relied on for the record) ---
    request_id: Mapped[int | None] = mapped_column(ForeignKey("requests.id"))
    request_line_id: Mapped[int | None] = mapped_column(ForeignKey("request_lines.id"))
    # One history row per scan; unique so re-closing a line can't duplicate the record.
    scan_id: Mapped[int | None] = mapped_column(ForeignKey("scans.id"), unique=True)
    qty_requested: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))  # line context

    # --- when this immutable record was written (Mark done time) ---
    closed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("idx_feed_history_date", "feed_date"),
        Index("idx_feed_history_material", "material_code"),
        Index("idx_feed_history_line", "production_line_id"),
    )
