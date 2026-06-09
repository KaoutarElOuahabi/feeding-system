"""user_lines, per-PN daily_plan, weekly_adjustments (Stage A)

- user_lines: which lines a team leader is assigned to.
- weekly_adjustments: manual freeze/release of a PN+material's weekly remaining.
- daily_plan gains part_number_id and a new unique (plan_date, line, part_number,
  material) so the same shared RM can be planned/tracked separately under each PN.

The daily_plan table is recreated (it was line-pooled and must be re-imported
per part number with ingest_weekly_plan.py). On SQLite this is the reliable way
to swap the unique constraint.

Revision ID: 0004
Revises: 0003
Create Date: 2026-06-09

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_lines",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("line_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_user_lines_user_id_users"
        ),
        sa.ForeignKeyConstraint(
            ["line_id"],
            ["production_lines.id"],
            name="fk_user_lines_line_id_production_lines",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_user_lines"),
        sa.UniqueConstraint("user_id", "line_id", name="uq_user_lines_user_line"),
    )

    op.create_table(
        "weekly_adjustments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("week_start", sa.Date(), nullable=False),
        sa.Column("part_number_id", sa.Integer(), nullable=False),
        sa.Column("material_code", sa.String(length=40), nullable=False),
        sa.Column(
            "manual_adjustment",
            sa.Numeric(precision=14, scale=3),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("frozen", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("set_by", sa.Integer(), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["part_number_id"], ["part_numbers.id"], name="fk_weekly_adj_part_number"
        ),
        sa.ForeignKeyConstraint(
            ["material_code"], ["materials.material_code"], name="fk_weekly_adj_material"
        ),
        sa.ForeignKeyConstraint(["set_by"], ["users.id"], name="fk_weekly_adj_set_by"),
        sa.PrimaryKeyConstraint("id", name="pk_weekly_adjustments"),
        sa.UniqueConstraint(
            "week_start", "part_number_id", "material_code", name="uq_weekly_adj"
        ),
    )

    # Recreate daily_plan with part_number_id and the new unique constraint.
    op.drop_table("daily_plan")
    op.create_table(
        "daily_plan",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plan_date", sa.Date(), nullable=False),
        sa.Column("production_line_id", sa.Integer(), nullable=False),
        sa.Column("part_number_id", sa.Integer(), nullable=True),
        sa.Column("material_code", sa.String(length=40), nullable=False),
        sa.Column("qty_needed_today", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["production_line_id"],
            ["production_lines.id"],
            name="fk_daily_plan_production_line_id_production_lines",
        ),
        sa.ForeignKeyConstraint(
            ["part_number_id"],
            ["part_numbers.id"],
            name="fk_daily_plan_part_number_id_part_numbers",
        ),
        sa.ForeignKeyConstraint(
            ["material_code"],
            ["materials.material_code"],
            name="fk_daily_plan_material_code_materials",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_daily_plan"),
        sa.UniqueConstraint(
            "plan_date",
            "production_line_id",
            "part_number_id",
            "material_code",
            name="uq_daily_plan_pn",
        ),
    )


def downgrade() -> None:
    op.drop_table("daily_plan")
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
    op.drop_table("weekly_adjustments")
    op.drop_table("user_lines")
