"""orders(customer_id, created_at) index, plain op.create_index

Revision ID: c01
"""
import sqlalchemy as sa  # noqa: F401
from alembic import op

revision = "c01"
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_index("ix_orders_customer_created", "orders", ["customer_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_orders_customer_created", table_name="orders")
