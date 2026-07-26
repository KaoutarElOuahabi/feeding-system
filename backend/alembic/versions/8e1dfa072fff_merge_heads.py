"""merge heads

Revision ID: 8e1dfa072fff
Revises: 0016_force_password_change, 0019
Create Date: 2026-07-26 19:25:50.816346

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8e1dfa072fff'
down_revision: str | None = ('0016_force_password_change', '0019')
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
