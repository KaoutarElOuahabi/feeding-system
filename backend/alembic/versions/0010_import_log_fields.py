"""stock_import_log.import_type + imported_by (Stage E — in-app import)

The import log now serves both LT10 stock and weekly-plan uploads done through the
app. ``import_type`` ('plan' | 'lt10') distinguishes them and ``imported_by`` records
the user who ran it (null for older CLI runs).

Revision ID: 0010
Revises: 0009
Create Date: 2026-06-11

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("stock_import_log", schema=None) as batch:
        batch.add_column(sa.Column("import_type", sa.String(length=20), nullable=True))
        batch.add_column(sa.Column("imported_by", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_stock_import_log_imported_by_users", "users", ["imported_by"], ["id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("stock_import_log", schema=None) as batch:
        batch.drop_constraint("fk_stock_import_log_imported_by_users", type_="foreignkey")
        batch.drop_column("imported_by")
        batch.drop_column("import_type")