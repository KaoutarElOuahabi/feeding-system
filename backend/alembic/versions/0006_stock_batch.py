"""stock.batch (FIFO by Batch number — Stage B)

Adds the LT10 ``Batch`` column to stock and folds it into the per-box unique key
so two batches in the same bin stay distinct (needed for FIFO ordering). Re-import
LT10 (ingest_lt10.py) to populate batches.

Revision ID: 0006
Revises: 0005
Create Date: 2026-06-10

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# v_open_requests reads stock, so drop it while stock is rebuilt by the batch
# migration and recreate it afterwards (definition unchanged from 0005).
_V_OPEN_REQUESTS = """
CREATE VIEW v_open_requests AS
SELECT
    rl.id              AS line_id,
    r.id               AS request_id,
    pl.name            AS production_line,
    pn.part_number,
    rl.material_code,
    m.description      AS material_desc,
    rl.quantity        AS qty_requested,
    rl.status,
    r.created_at       AS requested_at,
    COALESCE(s.qty_on_hand, 0) AS qty_in_stock
FROM request_lines rl
JOIN requests r           ON r.id = rl.request_id
JOIN production_lines pl  ON pl.id = r.production_line_id
LEFT JOIN part_numbers pn ON pn.id = r.part_number_id
JOIN materials m          ON m.material_code = rl.material_code
LEFT JOIN (
    SELECT material_code, SUM(quantity) AS qty_on_hand
    FROM stock GROUP BY material_code
) s ON s.material_code = rl.material_code
WHERE rl.status = 'SENT'
ORDER BY r.created_at;
"""


def upgrade() -> None:
    op.execute("DROP VIEW IF EXISTS v_open_requests")
    with op.batch_alter_table("stock", schema=None) as batch:
        batch.add_column(
            sa.Column(
                "batch", sa.String(length=40), server_default=sa.text("''"), nullable=False
            )
        )
        batch.drop_constraint("uq_stock_hu", type_="unique")
        batch.create_unique_constraint(
            "uq_stock_hu",
            ["storage_type", "storage_bin", "material_code", "hu", "batch"],
        )
    op.execute(_V_OPEN_REQUESTS)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS v_open_requests")
    with op.batch_alter_table("stock", schema=None) as batch:
        batch.drop_constraint("uq_stock_hu", type_="unique")
        batch.create_unique_constraint(
            "uq_stock_hu",
            ["storage_type", "storage_bin", "material_code", "hu"],
        )
        batch.drop_column("batch")
    op.execute(_V_OPEN_REQUESTS)
