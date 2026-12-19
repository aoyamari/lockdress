"""unique index on customers(email), raw SQL

Revision ID: c02
"""
import sqlalchemy as sa
from alembic import op

revision = "c02"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        conn = op.get_bind()
        has_invalid_index = conn.execute(
            sa.text(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM pg_index i
                    JOIN pg_class c ON c.oid = i.indexrelid
                    JOIN pg_class t ON t.oid = i.indrelid
                    WHERE c.relname = 'ux_customers_email'
                      AND t.oid = to_regclass('customers')
                      AND NOT i.indisvalid
                )
                """
            )
        ).scalar()
        if has_invalid_index:
            op.execute("DROP INDEX CONCURRENTLY IF EXISTS ux_customers_email")
        op.execute(
            "CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS "
            "ux_customers_email ON customers (email)"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ux_customers_email")
