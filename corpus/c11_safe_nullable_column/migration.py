"""orders.coupon_code text NULL

Revision ID: c11
"""
import sqlalchemy as sa  # noqa: F401
from alembic import op

revision = "c11"
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.add_column("orders", sa.Column("coupon_code", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("orders", "coupon_code")
