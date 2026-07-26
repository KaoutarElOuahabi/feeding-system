"""materials.material_type

Adds an informational classification column to materials: FERT (finished good),
HALB (semi-finished), or ROH (raw material). Nullable — purely for display and
filtering in the Materials master-data editor/import; does not drive any
business logic (freeze/restriction scoping is unaffected and remains keyed by
part_number + material_code as before).

Revision ID: 0018
Revises: 0017_request_line_no_stock
Create Date: 2026-08-01

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0018"
down_revision: str | None = "0017_request_line_no_stock"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("materials", sa.Column("material_type", sa.String(length=10), nullable=True))


def downgrade() -> None:
    op.drop_column("materials", "material_type")
