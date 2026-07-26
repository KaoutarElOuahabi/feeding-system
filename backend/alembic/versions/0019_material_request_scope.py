"""materials.request_scope

Adds a display-scoping column to materials: which request screen should list
the material as requestable.
  - 'PREP' -> only the preparation-area picker (needs prep/assembly into a HALB
              before it can go to the line)
  - 'TL'   -> only the team-leader picker (ready-to-use, feeds straight to
              assembly)
  - 'BOTH' -> both pickers
  - NULL   -> unclassified; treated as visible in BOTH pickers ("fail open" so a
              not-yet-classified material is never hidden/missed).

Purely a display filter for the request-material pickers — does not touch
freeze/cap/request-validation logic, which stays keyed by part_number +
material_code exactly as before.

Revision ID: 0019
Revises: 0018
Create Date: 2026-07-26

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("materials", sa.Column("request_scope", sa.String(length=10), nullable=True))


def downgrade() -> None:
    op.drop_column("materials", "request_scope")
