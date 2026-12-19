"""orders.note NOT NULL, op.alter_column(nullable=False)

Revision ID: c05
"""
import sqlalchemy as sa  # noqa: F401
from alembic import op

revision = "c05"
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.alter_column("orders", "note", existing_type=sa.Text(), nullable=False)


def downgrade() -> None:
    op.alter_column("orders", "note", existing_type=sa.Text(), nullable=True)
