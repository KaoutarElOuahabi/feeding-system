"""scans.batch (exact batch traceability — Stage B3)

Stores the fed box's batch on the scan row at scan time, so the history page reads
it directly instead of joining back to the (re-importable) stock table. Existing
scans are backfilled from the current stock by HU + bin.

Revision ID: 0007
Revises: 0006
Create Date: 2026-06-10

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("scans", schema=None) as batch:
        batch.add_column(
            sa.Column(
                "batch", sa.String(length=40), server_default=sa.text("''"), nullable=False
            )
        )
    # Backfill existing scans from current stock (best-effort, by HU + bin).
    op.execute(
        """
        UPDATE scans SET batch = COALESCE((
            SELECT s.batch FROM stock s
            WHERE s.hu = scans.hu AND s.storage_bin = scans.storage_bin
            LIMIT 1
        ), '')
        WHERE batch = '' OR batch IS NULL
        """
    )


def downgrade() -> None:
    with op.batch_alter_table("scans", schema=None) as batch:
        batch.drop_column("batch")
