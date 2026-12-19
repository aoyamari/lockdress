"""CHECK amount_cents >= 0, op.create_check_constraint

Revision ID: c04
"""
import sqlalchemy as sa  # noqa: F401
from alembic import op

revision = "c04"
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_check_constraint("ck_orders_amount_nonneg", "orders", "amount_cents >= 0")


def downgrade() -> None:
    op.drop_constraint("ck_orders_amount_nonneg", "orders", type_="check")
