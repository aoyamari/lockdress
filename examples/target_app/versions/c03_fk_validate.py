"""FK orders.customer_id -> customers.id, op.create_foreign_key

Revision ID: c03
"""
import sqlalchemy as sa  # noqa: F401
from alembic import op

revision = "c03"
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_foreign_key("fk_orders_customer", "orders", "customers", ["customer_id"], ["id"])


def downgrade() -> None:
    op.drop_constraint("fk_orders_customer", "orders", type_="foreignkey")
