"""add no-stock workflow fields to request_lines

Revision ID: 0017_request_line_no_stock
Revises: 31d8c310a8e9
Create Date: 2026-07-25 11:00:00.000000
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "0017_request_line_no_stock"
down_revision = "31d8c310a8e9"
branch_labels = None
depends_on = None


V_OPEN_REQUESTS_SQL = """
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


def _drop_open_requests_view_sqlite() -> None:
    op.execute(sa.text("DROP VIEW IF EXISTS v_open_requests"))


def _create_open_requests_view_sqlite() -> None:
    op.execute(sa.text(V_OPEN_REQUESTS_SQL))


def _upgrade_sqlite() -> None:
    _drop_open_requests_view_sqlite()
    # A failed previous batch migration can leave this temp table behind.
    op.execute(sa.text("DROP TABLE IF EXISTS _alembic_tmp_request_lines"))

    with op.batch_alter_table("request_lines") as batch_op:
        batch_op.add_column(sa.Column("no_stock_reason", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("no_stock_by", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("no_stock_at", sa.DateTime(), nullable=True))
        batch_op.create_foreign_key(
            "fk_request_lines_no_stock_by_users",
            "users",
            ["no_stock_by"],
            ["id"],
        )

    _create_open_requests_view_sqlite()

def _downgrade_sqlite() -> None:
    # Ensure no row keeps NO_STOCK before removing the related columns.
    op.execute(
        sa.text(
            "UPDATE request_lines SET status = 'IN_PROGRESS' "
            "WHERE status = 'NO_STOCK'"
        )
    )

    _drop_open_requests_view_sqlite()
    op.execute(sa.text("DROP TABLE IF EXISTS _alembic_tmp_request_lines"))

    with op.batch_alter_table("request_lines") as batch_op:
        batch_op.drop_constraint("fk_request_lines_no_stock_by_users", type_="foreignkey")
        batch_op.drop_column("no_stock_at")
        batch_op.drop_column("no_stock_by")
        batch_op.drop_column("no_stock_reason")

    _create_open_requests_view_sqlite()


def _upgrade_postgresql() -> None:
    op.add_column("request_lines", sa.Column("no_stock_reason", sa.String(length=200), nullable=True))
    op.add_column("request_lines", sa.Column("no_stock_by", sa.Integer(), nullable=True))
    op.add_column("request_lines", sa.Column("no_stock_at", sa.DateTime(), nullable=True))
    op.create_foreign_key(
        "fk_request_lines_no_stock_by_users",
        "request_lines",
        "users",
        ["no_stock_by"],
        ["id"],
    )

def _downgrade_postgresql() -> None:
    op.execute(
        sa.text(
            "UPDATE request_lines SET status = 'IN_PROGRESS' "
            "WHERE status = 'NO_STOCK'"
        )
    )

    op.drop_constraint("fk_request_lines_no_stock_by_users", "request_lines", type_="foreignkey")
    op.drop_column("request_lines", "no_stock_at")
    op.drop_column("request_lines", "no_stock_by")
    op.drop_column("request_lines", "no_stock_reason")


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        _upgrade_sqlite()
    else:
        _upgrade_postgresql()


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        _downgrade_sqlite()
    else:
        _downgrade_postgresql()
