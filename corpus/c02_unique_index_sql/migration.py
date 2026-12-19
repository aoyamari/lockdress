"""unique index on customers(email), raw SQL

Revision ID: c02
"""
import sqlalchemy as sa  # noqa: F401
from alembic import op

revision = "c02"
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.execute("CREATE UNIQUE INDEX ux_customers_email ON customers (email)")


def downgrade() -> None:
    op.execute("DROP INDEX ux_customers_email")
