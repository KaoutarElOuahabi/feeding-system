"""user_presence_tracking

Revision ID: 0015_user_presence_tracking
Revises: 31d8c310a8e9
Create Date: 2026-06-20 20:45:00

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0015_user_presence_tracking"
down_revision: str | None = "31d8c310a8e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_columns = {col["name"] for col in inspector.get_columns("users")}

    if "last_login_at" not in existing_columns:
        op.add_column("users", sa.Column("last_login_at", sa.DateTime(), nullable=True))
    if "last_seen_at" not in existing_columns:
        op.add_column("users", sa.Column("last_seen_at", sa.DateTime(), nullable=True))
    if "session_started_at" not in existing_columns:
        op.add_column("users", sa.Column("session_started_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_columns = {col["name"] for col in inspector.get_columns("users")}

    if "session_started_at" in existing_columns:
        op.drop_column("users", "session_started_at")
    if "last_seen_at" in existing_columns:
        op.drop_column("users", "last_seen_at")
    if "last_login_at" in existing_columns:
        op.drop_column("users", "last_login_at")
