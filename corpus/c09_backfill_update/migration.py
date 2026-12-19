"""normalize orders.status in one UPDATE

Revision ID: c09
"""
import sqlalchemy as sa  # noqa: F401
from alembic import op

revision = "c09"
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.execute("UPDATE orders SET status = lower(status) WHERE status <> lower(status)")


def downgrade() -> None:
    pass  # data change: not reversible
