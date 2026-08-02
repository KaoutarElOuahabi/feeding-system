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
    Text,
    UniqueConstraint,
    false,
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
    # True for a manually-created "preparation zone" / shared-id (groups
    # preparer-role users so their demand history is shared). False for a real
    # production line, which is only ever created by the master-data import
    # (LT10 / weekly plan) - never manually.
    is_zone: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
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
    # Informational classification (FERT/HALB/ROH). Does not drive any business
    # logic — freeze/restriction scoping stays keyed by part_number + material_code.
    material_type: Mapped[str | None] = mapped_column(String(10))
    # Which request screen should list this material as requestable:
    #   'PREP' -> only the preparation-area picker (needs prep/assembly into a
    #             HALB before it can go to the line)
    #   'TL'   -> only the team-leader picker (ready-to-use, feeds straight to
    #             assembly)
    #   'BOTH' -> both pickers
    #   NULL   -> unclassified; treated as visible in BOTH pickers ("fail open"
    #             so a not-yet-classified material is never hidden/missed) until
    #             procurement sets it explicitly.
    # Display-only: never affects freeze/cap/request-validation logic.
    request_scope: Mapped[str | None] = mapped_column(String(10))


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
    # Which FERT (part number) this demand belongs to. Weekly limits are tracked
    # per part_number + material (Stage A), so the same shared RM can have a
    # separate allowance under each PN. Nullable for the legacy line-level path
    # and the no-plan case.
    part_number_id: Mapped[int | None] = mapped_column(
        ForeignKey("part_numbers.id")
    )
    material_code: Mapped[str] = mapped_column(
        ForeignKey("materials.material_code"), nullable=False
    )
    qty_needed_today: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    # One plan row per material per part number per line per day.
    __table_args__ = (
        UniqueConstraint(
            "plan_date",
            "production_line_id",
            "part_number_id",
            "material_code",
            name="uq_daily_plan_pn",
        ),
    )


class WeeklyAdjustment(Base):
    """Manual freeze/release override of a PN+material's weekly remaining.

    Set by procurement/admin. ``manual_adjustment`` is signed: negative reduces
    the weekly allowance (the formula's manual_reduction), positive adds to it
    (procurement_added / a release). ``frozen`` hard-forces remaining to 0
    regardless of plan. Keyed per ISO week (Monday), so it resets when the new
    week's plan is imported.

        weekly_remaining = 0 if frozen
                           else max(weekly_total - weekly_used + manual_adjustment, 0)
    """

    __tablename__ = "weekly_adjustments"

    id: Mapped[int] = mapped_column(primary_key=True)
    week_start: Mapped[date] = mapped_column(Date, nullable=False)  # Monday
    part_number_id: Mapped[int] = mapped_column(
        ForeignKey("part_numbers.id"), nullable=False
    )
    material_code: Mapped[str] = mapped_column(
        ForeignKey("materials.material_code"), nullable=False
    )
    manual_adjustment: Mapped[Decimal] = mapped_column(
        Numeric(14, 3), nullable=False, server_default=text("0")
    )
    frozen: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
    set_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    comment: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "week_start", "part_number_id", "material_code", name="uq_weekly_adj"
        ),
    )
