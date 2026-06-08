"""daily_plan table

Adds the per-line daily demand table used to cap production requests against
the day's plan (remaining = qty_needed_today - already requested today).

Constraint/index names follow the metadata naming convention so future
autogenerate runs produce no spurious diff.

Revision ID: 0002
Revises: 0001
Create Date: 2026-06-08

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "daily_plan",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plan_date", sa.Date(), nullable=False),
        sa.Column("production_line_id", sa.Integer(), nullable=False),
        sa.Column("material_code", sa.String(length=40), nullable=False),
        sa.Column("qty_needed_today", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["production_line_id"],
            ["production_lines.id"],
            name="fk_daily_plan_production_line_id_production_lines",
        ),
        sa.ForeignKeyConstraint(
            ["material_code"],
            ["materials.material_code"],
            name="fk_daily_plan_material_code_materials",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_daily_plan"),
        sa.UniqueConstraint(
            "plan_date", "production_line_id", "material_code", name="uq_daily_plan_plan_date"
        ),
    )


def downgrade() -> None:
    op.drop_table("daily_plan")
