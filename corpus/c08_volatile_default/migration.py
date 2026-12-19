"""orders.public_id uuid NOT NULL DEFAULT gen_random_uuid()

Revision ID: c08
"""
import sqlalchemy as sa  # noqa: F401
from alembic import op

revision = "c08"
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.add_column("orders", sa.Column("public_id", sa.Uuid(), nullable=False, server_default=sa.text("gen_random_uuid()")))


def downgrade() -> None:
    op.drop_column("orders", "public_id")
