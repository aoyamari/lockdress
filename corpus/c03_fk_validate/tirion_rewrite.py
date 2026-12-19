"""FK orders.customer_id -> customers.id, op.create_foreign_key

Revision ID: c03
"""
import time

import sqlalchemy as sa  # noqa: F401
from alembic import op
from sqlalchemy.exc import DBAPIError

revision = "c03"
down_revision = None
branch_labels = None
depends_on = None

_POLL_INTERVAL_SECONDS = 0.05

# Find long transactions that hold (or are waiting for) a lock on the table.
# Resolve the relation OID via pg_class instead of 'table'::regclass so that
# polling never takes a lock on the table itself.
_LONG_TRANSACTION_QUERY = sa.text(
    """
    SELECT count(*)
    FROM pg_locks l
    JOIN pg_stat_activity a ON a.pid = l.pid
    WHERE l.relation = (
        SELECT c.oid
        FROM pg_class c
        WHERE c.relname = :table
          AND c.relkind IN ('r', 'p')
          AND pg_table_is_visible(c.oid)
        LIMIT 1
    )
      AND l.pid <> pg_backend_pid()
      AND (
          a.state LIKE 'idle in transaction%'
          OR (
              a.state = 'active'
              AND clock_timestamp() - a.query_start > interval '200 milliseconds'
          )
      )
    """
)


def _sqlstate(exc):
    orig = getattr(exc, "orig", None)
    return getattr(orig, "pgcode", None) or getattr(orig, "sqlstate", None)


def _wait_for_no_long_transactions(table: str) -> None:
    bind = op.get_bind()
    while bind.execute(_LONG_TRANSACTION_QUERY, {"table": table}).scalar():
        time.sleep(_POLL_INTERVAL_SECONDS)


def _run_with_lock_timeout_retry(table: str, statement: str) -> None:
    while True:
        _wait_for_no_long_transactions(table)
        op.execute(sa.text("SET lock_timeout = '100ms'"))
        try:
            op.execute(sa.text(statement))
            return
        except DBAPIError as exc:
            if _sqlstate(exc) != "55P03":
                raise
        finally:
            op.execute(sa.text("RESET lock_timeout"))
        time.sleep(_POLL_INTERVAL_SECONDS)


def upgrade() -> None:
    with op.get_context().autocommit_block():
        _run_with_lock_timeout_retry(
            "orders",
            "ALTER TABLE orders "
            "ADD CONSTRAINT fk_orders_customer FOREIGN KEY (customer_id) "
            "REFERENCES customers (id) NOT VALID",
        )
        op.execute(
            sa.text(
                "ALTER TABLE orders VALIDATE CONSTRAINT fk_orders_customer"
            )
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        _run_with_lock_timeout_retry(
            "orders",
            "ALTER TABLE orders DROP CONSTRAINT fk_orders_customer",
        )
