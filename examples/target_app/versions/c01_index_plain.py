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
    index_name = "ix_orders_customer_created"
    with op.get_context().autocommit_block():
        is_valid = op.get_bind().execute(
            sa.text("SELECT indisvalid FROM pg_index WHERE indexrelid = to_regclass(:name)"),
            {"name": index_name},
        ).scalar()
        if is_valid is False or is_valid is False:
            op.execute(f'DROP INDEX CONCURRENTLY IF EXISTS "{index_name}"')
        op.execute(
            f'CREATE INDEX CONCURRENTLY IF NOT EXISTS "{index_name}" '
            'ON "orders" ("customer_id", "created_at")'
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute('DROP INDEX CONCURRENTLY IF EXISTS "ix_orders_customer_created"')
