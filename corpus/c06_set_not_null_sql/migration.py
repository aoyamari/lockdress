"""customers.email NOT NULL, raw SQL

Revision ID: c06
"""
import sqlalchemy as sa  # noqa: F401
from alembic import op

revision = "c06"
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.execute("ALTER TABLE customers ALTER COLUMN email SET NOT NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE customers ALTER COLUMN email DROP NOT NULL")
