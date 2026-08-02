"""production_lines.is_zone

Distinguishes real production lines (owned by master-data import: LT10 /
weekly plan) from manually-created "preparation zones" / shared-ids used only
to group preparation-role users so their demand history can be shared.

Both kinds live in the same `production_lines` table (requests already point
to `production_line_id` regardless of kind) - this column is purely a
classification flag used by:
  - GET /production-lines?is_zone=... to filter the picker shown in Admin > Users
  - POST /admin/production-lines(is_zone=True) to create a zone instead of a
    real line

Revision ID: 0020
Revises: 8e1dfa072fff
Create Date: 2026-07-27

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0020"
down_revision: str | None = "8e1dfa072fff"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "production_lines",
        sa.Column("is_zone", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("production_lines", "is_zone")
