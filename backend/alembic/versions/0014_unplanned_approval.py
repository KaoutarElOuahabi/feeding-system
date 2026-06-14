"""requests unplanned approval gate (procurement approves/rejects unplanned)

Adds the procurement gate for UNPLANNED requests: ``unplanned_status``
(PENDING/APPROVED/REJECTED), ``approved_at`` (when feeding may start),
``rejected_reason`` and ``decided_by``. Planned requests leave these NULL.

Existing unplanned rows (is_planned=false) were already feedable under the old
behaviour, so they are back-filled to APPROVED to preserve it; new unplanned
requests are created PENDING by the app and locked until procurement approves.

Revision ID: 0014
Revises: 0013
Create Date: 2026-06-14

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Plain ADD COLUMN (no batch rebuild): `requests` is referenced by FKs from
    # request_lines and feed_history, so SQLite can't drop/rename it in a rebuild.
    op.add_column("requests", sa.Column("unplanned_status", sa.String(length=15), nullable=True))
    op.add_column("requests", sa.Column("approved_at", sa.DateTime(), nullable=True))
    op.add_column("requests", sa.Column("rejected_reason", sa.String(length=40), nullable=True))
    op.add_column("requests", sa.Column("decided_by", sa.Integer(), nullable=True))

    # Preserve existing behaviour: unplanned requests already in the system were
    # feedable, so mark them APPROVED. Planned rows stay NULL.
    op.execute(
        "UPDATE requests SET unplanned_status = 'APPROVED' "
        "WHERE is_planned = false AND unplanned_status IS NULL"
    )


def downgrade() -> None:
    op.drop_column("requests", "decided_by")
    op.drop_column("requests", "rejected_reason")
    op.drop_column("requests", "approved_at")
    op.drop_column("requests", "unplanned_status")
