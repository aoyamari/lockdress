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
    bind = op.get_bind()
    with op.get_context().autocommit_block():
        has_invalid = bind.execute(
            sa.text(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM pg_index i
                    JOIN pg_class idx ON idx.oid = i.indexrelid
                    JOIN pg_class tbl ON tbl.oid = i.indrelid
                    JOIN pg_namespace ns ON ns.oid = tbl.relnamespace
                    WHERE idx.relname = 'ux_customers_email'
                      AND idx.relnamespace = ns.oid
                      AND tbl.relname = 'customers'
                      AND ns.nspname = current_schema()
                      AND NOT i.indisvalid
                )
                """
            )
        ).scalar()
        if has_invalid:
            op.execute("DROP INDEX CONCURRENTLY ux_customers_email")
        op.execute(
            "CREATE UNIQUE INDEX CONCURRENTLY ux_customers_email "
            "ON customers (email)"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ux_customers_email")
