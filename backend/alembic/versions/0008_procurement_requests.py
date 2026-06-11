"""procurement_requests (Stage C — procurement loop)

The control loop for exceeding the weekly quantity: a team leader raises a request
for more of a (part_number, material) once its weekly remaining is 0; procurement
claims it (accepted_by) and approves a quantity (added back to that week's
remaining) or rejects it with a reason. Never hard-deleted (status carries history).

Revision ID: 0008
Revises: 0007
Create Date: 2026-06-11

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "procurement_requests",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("production_line_id", sa.Integer(), nullable=False),
        sa.Column("part_number_id", sa.Integer(), nullable=False),
        sa.Column("material_code", sa.String(length=40), nullable=False),
        sa.Column("week_start", sa.Date(), nullable=False),
        sa.Column("qty_requested", sa.Numeric(14, 3), nullable=False),
        sa.Column("qty_approved", sa.Numeric(14, 3), nullable=True),
        sa.Column(
            "status", sa.String(length=15), server_default=sa.text("'PENDING'"), nullable=False
        ),
        sa.Column("requested_by", sa.Integer(), nullable=False),
        sa.Column("accepted_by", sa.Integer(), nullable=True),
        sa.Column("requester_comment", sa.Text(), nullable=True),
        sa.Column("procurement_comment", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["production_line_id"], ["production_lines.id"]),
        sa.ForeignKeyConstraint(["part_number_id"], ["part_numbers.id"]),
        sa.ForeignKeyConstraint(["material_code"], ["materials.material_code"]),
        sa.ForeignKeyConstraint(["requested_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["accepted_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_proc_requests_status", "procurement_requests", ["status"]
    )
    op.create_index(
        "idx_proc_requests_requested_by", "procurement_requests", ["requested_by"]
    )


def downgrade() -> None:
    op.drop_index("idx_proc_requests_requested_by", table_name="procurement_requests")
    op.drop_index("idx_proc_requests_status", table_name="procurement_requests")
    op.drop_table("procurement_requests")
