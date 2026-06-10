"""scans table, request_lines.qty_fed, stock.hu (Stage B)

- request_lines gains qty_fed; status CONFIRMED is migrated to DONE.
- scans: one HU box scanned into a request line (proof of feeding).
- stock is recreated with an hu column and a per-HU unique key
  (storage_type, storage_bin, material_code, hu). Re-import LT10 to repopulate
  per-HU rows (ingest_lt10.py).

Revision ID: 0005
Revises: 0004
Create Date: 2026-06-09

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# v_open_requests reads both request_lines and stock, so it must be dropped while
# those tables are rebuilt and recreated afterwards (definition from 0001).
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

    # request_lines.qty_fed + migrate the retired CONFIRMED status to DONE.
    with op.batch_alter_table("request_lines", schema=None) as batch:
        batch.add_column(
            sa.Column(
                "qty_fed",
                sa.Numeric(precision=14, scale=3),
                server_default=sa.text("0"),
                nullable=False,
            )
        )
    op.execute("UPDATE request_lines SET status = 'DONE' WHERE status = 'CONFIRMED'")

    op.create_table(
        "scans",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_line_id", sa.Integer(), nullable=False),
        sa.Column("hu", sa.String(length=40), nullable=False),
        sa.Column("qty_scanned", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("storage_bin", sa.String(length=30), nullable=True),
        sa.Column("scanned_by", sa.Integer(), nullable=False),
        sa.Column("scanned_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        # Soft-delete for undo: a voided scan is an undone mis-scan, kept for audit.
        sa.Column("voided", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("voided_by", sa.Integer(), nullable=True),
        sa.Column("voided_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ["request_line_id"],
            ["request_lines.id"],
            name="fk_scans_request_line_id_request_lines",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["scanned_by"], ["users.id"], name="fk_scans_scanned_by_users"
        ),
        sa.ForeignKeyConstraint(
            ["voided_by"], ["users.id"], name="fk_scans_voided_by_users"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_scans"),
    )
    op.create_index("idx_scans_request_line", "scans", ["request_line_id"])

    # Recreate stock with the hu column and a per-HU unique key.
    op.drop_table("stock")
    op.create_table(
        "stock",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("material_code", sa.String(length=40), nullable=False),
        sa.Column("storage_type", sa.String(length=10), nullable=True),
        sa.Column("storage_bin", sa.String(length=30), nullable=True),
        sa.Column("hu", sa.String(length=40), server_default=sa.text("''"), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=14, scale=3), server_default=sa.text("0"), nullable=False),
        sa.Column("last_updated", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["material_code"], ["materials.material_code"], name="fk_stock_material_code_materials"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_stock"),
        sa.UniqueConstraint(
            "storage_type", "storage_bin", "material_code", "hu", name="uq_stock_hu"
        ),
    )
    op.create_index("idx_stock_material", "stock", ["material_code"])
    op.create_index("idx_stock_hu", "stock", ["hu"])

    op.execute(_V_OPEN_REQUESTS)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS v_open_requests")
    op.drop_table("stock")
    op.create_table(
        "stock",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("material_code", sa.String(length=40), nullable=False),
        sa.Column("storage_type", sa.String(length=10), nullable=True),
        sa.Column("storage_bin", sa.String(length=30), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=14, scale=3), server_default=sa.text("0"), nullable=False),
        sa.Column("last_updated", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["material_code"], ["materials.material_code"], name="fk_stock_material_code_materials"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_stock"),
        sa.UniqueConstraint("material_code", "storage_type", "storage_bin"),
    )
    op.create_index("idx_stock_material", "stock", ["material_code"])

    op.drop_index("idx_scans_request_line", table_name="scans")
    op.drop_table("scans")
    op.execute("UPDATE request_lines SET status = 'CONFIRMED' WHERE status = 'DONE'")
    with op.batch_alter_table("request_lines", schema=None) as batch:
        batch.drop_column("qty_fed")

    op.execute(_V_OPEN_REQUESTS)
