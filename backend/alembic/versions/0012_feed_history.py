"""feed history (Stage V1 Step 5 — permanent frozen feed record)

Creates ``feed_history``: an immutable, date-filed book of every completed feed.
When a request line is marked done, one row is written per non-voided scan — a
frozen snapshot of the box as fed (material, batch, HU, qty, line, PN, who/when).

It is separate from the live ``stock`` table and is never written by the LT10 or
plan imports, so re-importing a fresh stock/plan file leaves this history intact.

Revision ID: 0012
Revises: 0011
Create Date: 2026-06-13

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "feed_history",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("feed_date", sa.Date(), nullable=False),
        sa.Column("material_code", sa.String(length=40), nullable=False),
        sa.Column("material_desc", sa.String(length=200), nullable=True),
        sa.Column("batch", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("hu", sa.String(length=40), nullable=False),
        sa.Column("qty", sa.Numeric(14, 3), nullable=False),
        sa.Column("uom", sa.String(length=10), nullable=True),
        sa.Column("production_line_id", sa.Integer(), nullable=True),
        sa.Column("production_line", sa.String(length=120), nullable=True),
        sa.Column("part_number_id", sa.Integer(), nullable=True),
        sa.Column("part_number", sa.String(length=40), nullable=True),
        sa.Column("fed_by", sa.Integer(), nullable=True),
        sa.Column("fed_by_name", sa.String(length=120), nullable=True),
        sa.Column("fed_by_personnel_id", sa.String(length=20), nullable=True),
        sa.Column("fed_at", sa.DateTime(), nullable=False),
        sa.Column("request_id", sa.Integer(), nullable=True),
        sa.Column("request_line_id", sa.Integer(), nullable=True),
        sa.Column("scan_id", sa.Integer(), nullable=True),
        sa.Column("qty_requested", sa.Numeric(14, 3), nullable=True),
        sa.Column("closed_by", sa.Integer(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(["production_line_id"], ["production_lines.id"]),
        sa.ForeignKeyConstraint(["part_number_id"], ["part_numbers.id"]),
        sa.ForeignKeyConstraint(["fed_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["request_id"], ["requests.id"]),
        sa.ForeignKeyConstraint(["request_line_id"], ["request_lines.id"]),
        sa.ForeignKeyConstraint(["scan_id"], ["scans.id"]),
        sa.ForeignKeyConstraint(["closed_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scan_id", name="uq_feed_history_scan"),
    )
    op.create_index("idx_feed_history_date", "feed_history", ["feed_date"])
    op.create_index("idx_feed_history_material", "feed_history", ["material_code"])
    op.create_index("idx_feed_history_line", "feed_history", ["production_line_id"])


def downgrade() -> None:
    op.drop_index("idx_feed_history_line", table_name="feed_history")
    op.drop_index("idx_feed_history_material", table_name="feed_history")
    op.drop_index("idx_feed_history_date", table_name="feed_history")
    op.drop_table("feed_history")
