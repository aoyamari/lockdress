"""audit_log table + plain index in the same migration

Revision ID: c12
"""
import sqlalchemy as sa  # noqa: F401
from alembic import op

revision = "c12"
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_table(
        "audit_log",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("order_id", sa.BigInteger(), nullable=False),
        sa.Column("event", sa.Text(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_audit_log_order", "audit_log", ["order_id"])


def downgrade() -> None:
    op.drop_table("audit_log")
