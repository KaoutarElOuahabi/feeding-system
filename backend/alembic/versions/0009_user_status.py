"""users.status (Stage D — signup approval lifecycle)

Adds the signup approval state (pending / active / rejected) to users. New rows
default to 'active'; every existing user is backfilled to 'active' so all current
seed/test accounts keep logging in. Login requires status='active' AND is_active.

Revision ID: 0009
Revises: 0008
Create Date: 2026-06-11

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch:
        batch.add_column(
            sa.Column(
                "status",
                sa.String(length=15),
                server_default=sa.text("'active'"),
                nullable=False,
            )
        )
    # Existing accounts are already approved — keep them logging in.
    op.execute("UPDATE users SET status = 'active' WHERE status IS NULL OR status = ''")


def downgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch:
        batch.drop_column("status")
