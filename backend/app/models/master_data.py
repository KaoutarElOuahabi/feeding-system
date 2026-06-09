"""Master data loaded from the SAP master-data export:
production lines, part numbers, materials, and the bill of materials.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    UniqueConstraint,
    func,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ProductionLine(Base):
    __tablename__ = "production_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=true()
    )


class PartNumber(Base):
    __tablename__ = "part_numbers"

    id: Mapped[int] = mapped_column(primary_key=True)
    part_number: Mapped[str] = mapped_column(String(40), nullable=False)
    production_line_id: Mapped[int] = mapped_column(
        ForeignKey("production_lines.id"), nullable=False
    )
    description: Mapped[str | None] = mapped_column(String(200))

    __table_args__ = (UniqueConstraint("part_number", "production_line_id"),)


class Material(Base):
    __tablename__ = "materials"

    # Kept as TEXT/VARCHAR (not numeric) to avoid scientific-notation corruption.
    material_code: Mapped[str] = mapped_column(String(40), primary_key=True)
    description: Mapped[str | None] = mapped_column(String(200))
    uom: Mapped[str | None] = mapped_column(String(10))  # unit of measure (PC, KG, M, L, ...)


class Bom(Base):
    __tablename__ = "bom"

    id: Mapped[int] = mapped_column(primary_key=True)
    part_number_id: Mapped[int] = mapped_column(
        ForeignKey("part_numbers.id", ondelete="CASCADE"), nullable=False
    )
    material_code: Mapped[str] = mapped_column(
        ForeignKey("materials.material_code"), nullable=False
    )
    qty_per_unit: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 3), server_default=text("1")
    )

    __table_args__ = (UniqueConstraint("part_number_id", "material_code"),)


class DailyPlan(Base):
    """Per-line daily demand: how much of each material is needed on a given day.

    Used by the production screen to cap requests against the day's plan
    (remaining = needed - already requested today).
    """

    __tablename__ = "daily_plan"

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_date: Mapped[date] = mapped_column(Date, nullable=False)
    production_line_id: Mapped[int] = mapped_column(
        ForeignKey("production_lines.id"), nullable=False
    )
    material_code: Mapped[str] = mapped_column(
        ForeignKey("materials.material_code"), nullable=False
    )
    qty_needed_today: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    # One plan row per material per line per day.
    __table_args__ = (
        UniqueConstraint("plan_date", "production_line_id", "material_code"),
    )
