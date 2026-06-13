"""requests.is_planned (Stage V1 Step 6 — unplanned PN requests)

Adds ``is_planned`` to ``requests``. A request is unplanned (false) when the
team leader picks a part number that has no daily_plan entry for today on that
line — it still loads materials from the BOM and feeds normally, but is routed
to the warehouse's separate "Unplanned" view instead of the planned board.

Existing rows are planned by default (server_default '1').

Revision ID: 0013
Revises: 0012
Create Date: 2026-06-13

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Plain ADD COLUMN (no batch table-rebuild): `requests` is referenced by FKs
    # from request_lines and feed_history, so a batch rebuild can't drop/rename it
    # on SQLite. SQLite supports adding a column with a constant default in place.
    op.add_column(
        "requests",
        sa.Column(
            "is_planned",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("1"),
        ),
    )


def downgrade() -> None:
    op.drop_column("requests", "is_planned")
