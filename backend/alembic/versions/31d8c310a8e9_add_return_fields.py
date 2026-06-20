"""add_return_fields

Revision ID: 31d8c310a8e9
Revises: 0014
Create Date: 2026-06-19 19:50:32.986396

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '31d8c310a8e9'
down_revision: str | None = '0014'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_columns = {col['name'] for col in inspector.get_columns('requests')}

    if 'is_return' not in existing_columns:
        bool_default = sa.text('0') if bind.dialect.name == 'sqlite' else sa.false()
        op.add_column(
            'requests',
            sa.Column('is_return', sa.Boolean(), server_default=bool_default, nullable=False),
        )

    if 'source_request_line_id' not in existing_columns:
        op.add_column(
            'requests',
            sa.Column('source_request_line_id', sa.Integer(), nullable=True),
        )

    if bind.dialect.name != 'sqlite':
        existing_fks = {
            fk.get('name')
            for fk in inspector.get_foreign_keys('requests')
            if fk.get('name')
        }
        fk_name = 'fk_requests_source_request_line_id_request_lines'
        if fk_name not in existing_fks:
            op.create_foreign_key(
                fk_name,
                'requests',
                'request_lines',
                ['source_request_line_id'],
                ['id'],
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if bind.dialect.name != 'sqlite':
        existing_fks = {
            fk.get('name')
            for fk in inspector.get_foreign_keys('requests')
            if fk.get('name')
        }
        fk_name = 'fk_requests_source_request_line_id_request_lines'
        if fk_name in existing_fks:
            op.drop_constraint(fk_name, 'requests', type_='foreignkey')

    existing_columns = {col['name'] for col in inspector.get_columns('requests')}
    if 'source_request_line_id' in existing_columns:
        op.drop_column('requests', 'source_request_line_id')
    if 'is_return' in existing_columns:
        op.drop_column('requests', 'is_return')
