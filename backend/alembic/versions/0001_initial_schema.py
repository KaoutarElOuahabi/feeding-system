"""initial schema

Creates the full Feeding System schema (tables, indexes, and the
v_open_requests view) to match schema.sql. Constraint/index names follow the
metadata naming convention so future autogenerate runs produce no spurious diff.

Note: the throwaway seed rows in schema.sql are intentionally NOT created here.
Seed users will be inserted by a dedicated script once Argon2id hashing exists
(Phase 3) — the bcrypt placeholders in schema.sql do not satisfy the spec.

Revision ID: 0001
Revises:
Create Date: 2026-06-07

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


V_OPEN_REQUESTS = """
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
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("personnel_id", sa.String(length=20), nullable=False),
        sa.Column("full_name", sa.String(length=120), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=20), server_default=sa.text("'team_leader'"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("personnel_id", name="uq_users_personnel_id"),
    )

    op.create_table(
        "production_lines",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_production_lines"),
        sa.UniqueConstraint("name", name="uq_production_lines_name"),
    )

    op.create_table(
        "materials",
        sa.Column("material_code", sa.String(length=40), nullable=False),
        sa.Column("description", sa.String(length=200), nullable=True),
        sa.PrimaryKeyConstraint("material_code", name="pk_materials"),
    )

    op.create_table(
        "part_numbers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("part_number", sa.String(length=40), nullable=False),
        sa.Column("production_line_id", sa.Integer(), nullable=False),
        sa.Column("description", sa.String(length=200), nullable=True),
        sa.ForeignKeyConstraint(
            ["production_line_id"],
            ["production_lines.id"],
            name="fk_part_numbers_production_line_id_production_lines",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_part_numbers"),
        sa.UniqueConstraint(
            "part_number", "production_line_id", name="uq_part_numbers_part_number"
        ),
    )

    op.create_table(
        "bom",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("part_number_id", sa.Integer(), nullable=False),
        sa.Column("material_code", sa.String(length=40), nullable=False),
        sa.Column("qty_per_unit", sa.Numeric(precision=12, scale=3), server_default=sa.text("1"), nullable=True),
        sa.ForeignKeyConstraint(
            ["part_number_id"],
            ["part_numbers.id"],
            name="fk_bom_part_number_id_part_numbers",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["material_code"],
            ["materials.material_code"],
            name="fk_bom_material_code_materials",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_bom"),
        sa.UniqueConstraint("part_number_id", "material_code", name="uq_bom_part_number_id"),
    )

    op.create_table(
        "stock",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("material_code", sa.String(length=40), nullable=False),
        sa.Column("storage_type", sa.String(length=10), nullable=True),
        sa.Column("storage_bin", sa.String(length=30), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=14, scale=3), server_default=sa.text("0"), nullable=False),
        sa.Column("last_updated", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["material_code"],
            ["materials.material_code"],
            name="fk_stock_material_code_materials",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_stock"),
        sa.UniqueConstraint(
            "material_code", "storage_type", "storage_bin", name="uq_stock_material_code"
        ),
    )
    op.create_index("idx_stock_material", "stock", ["material_code"])

    op.create_table(
        "requests",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("production_line_id", sa.Integer(), nullable=False),
        sa.Column("part_number_id", sa.Integer(), nullable=True),
        sa.Column("requested_by", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["production_line_id"],
            ["production_lines.id"],
            name="fk_requests_production_line_id_production_lines",
        ),
        sa.ForeignKeyConstraint(
            ["part_number_id"],
            ["part_numbers.id"],
            name="fk_requests_part_number_id_part_numbers",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["users.id"],
            name="fk_requests_requested_by_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_requests"),
    )

    op.create_table(
        "request_lines",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.Integer(), nullable=False),
        sa.Column("material_code", sa.String(length=40), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("status", sa.String(length=15), server_default=sa.text("'SENT'"), nullable=False),
        sa.Column("storage_unit", sa.String(length=30), nullable=True),
        sa.Column("prepared_by", sa.Integer(), nullable=True),
        sa.Column("prepared_at", sa.DateTime(), nullable=True),
        sa.Column("received_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_request_lines_quantity_positive"),
        sa.ForeignKeyConstraint(
            ["request_id"],
            ["requests.id"],
            name="fk_request_lines_request_id_requests",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["material_code"],
            ["materials.material_code"],
            name="fk_request_lines_material_code_materials",
        ),
        sa.ForeignKeyConstraint(
            ["prepared_by"],
            ["users.id"],
            name="fk_request_lines_prepared_by_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_request_lines"),
    )
    op.create_index("idx_reqlines_status", "request_lines", ["status"])
    op.create_index("idx_reqlines_request", "request_lines", ["request_id"])

    op.create_table(
        "stock_import_log",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("source_file", sa.String(length=255), nullable=True),
        sa.Column("rows_loaded", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("imported_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_stock_import_log"),
    )

    op.execute(V_OPEN_REQUESTS)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS v_open_requests")

    op.drop_table("stock_import_log")
    op.drop_index("idx_reqlines_request", table_name="request_lines")
    op.drop_index("idx_reqlines_status", table_name="request_lines")
    op.drop_table("request_lines")
    op.drop_table("requests")
    op.drop_index("idx_stock_material", table_name="stock")
    op.drop_table("stock")
    op.drop_table("bom")
    op.drop_table("part_numbers")
    op.drop_table("materials")
    op.drop_table("production_lines")
    op.drop_table("users")
