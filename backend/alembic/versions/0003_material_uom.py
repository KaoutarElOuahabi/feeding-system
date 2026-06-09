"""materials.uom

Adds a unit-of-measure column to materials (PC, KG, M, L, ...), populated by the
weekly plan import and surfaced on the Production New screen.

Revision ID: 0003
Revises: 0002
Create Date: 2026-06-09

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("materials", sa.Column("uom", sa.String(length=10), nullable=True))


def downgrade() -> None:
    op.drop_column("materials", "uom")
