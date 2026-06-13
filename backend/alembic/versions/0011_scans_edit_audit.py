"""scans edit audit (Stage V1 Step 4 — scan corrections)

Adds edited_by / edited_at so a scan's quantity can be corrected in place while
recording who changed it and when. A scan is never hard-deleted: removals set
``voided`` (existing), edits stamp these columns.

Revision ID: 0011
Revises: 0010
Create Date: 2026-06-13

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("scans", schema=None) as batch:
        batch.add_column(sa.Column("edited_by", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("edited_at", sa.DateTime(), nullable=True))
        batch.create_foreign_key(
            "fk_scans_edited_by_users", "users", ["edited_by"], ["id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("scans", schema=None) as batch:
        batch.drop_constraint("fk_scans_edited_by_users", type_="foreignkey")
        batch.drop_column("edited_at")
        batch.drop_column("edited_by")
