"""orders.amount_cents int -> bigint

Revision ID: c07
"""
import sqlalchemy as sa  # noqa: F401
from alembic import op

revision = "c07"
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.alter_column("orders", "amount_cents", existing_type=sa.Integer(), type_=sa.BigInteger())


def downgrade() -> None:
    op.alter_column("orders", "amount_cents", existing_type=sa.BigInteger(), type_=sa.Integer())
