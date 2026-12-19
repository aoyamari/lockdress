"""orders(status) index, already CONCURRENTLY

Revision ID: c10
"""
import sqlalchemy as sa  # noqa: F401
from alembic import op

revision = "c10"
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_orders_status ON orders (status)")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_orders_status")
