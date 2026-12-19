"""orders.note NOT NULL, op.alter_column(nullable=False)

Revision ID: c05
"""
import time

import sqlalchemy as sa
from alembic import op

revision = "c05"
down_revision = None
branch_labels = None
depends_on = None

_RETRY_DELAY_SECONDS = 0.05

_LONG_TRANSACTION_SQL = sa.text(
    """
    SELECT 1
    FROM pg_locks AS l
    JOIN pg_stat_activity AS a ON a.pid = l.pid
    WHERE l.relation = to_regclass('orders')
      AND l.database = (
          SELECT oid FROM pg_database WHERE datname = current_database()
      )
      AND l.pid <> pg_backend_pid()
      AND (
          a.state IN ('idle in transaction', 'idle in transaction (aborted)')
          OR (
              a.state = 'active'
              AND clock_timestamp() - a.query_start > interval '200 milliseconds'
          )
      )
    LIMIT 1
    """
)


def _wait_for_no_long_transactions(conn) -> None:
    while conn.execute(_LONG_TRANSACTION_SQL).first() is not None:
        time.sleep(_RETRY_DELAY_SECONDS)


def _is_lock_timeout(exc: sa.exc.DBAPIError) -> bool:
    if getattr(exc.orig, "pgcode", None) == "55P03":
        return True
    return "lock timeout" in str(exc).lower()


def _execute_with_lock_timeout(conn, sql: str) -> None:
    while True:
        _wait_for_no_long_transactions(conn)
        try:
            conn.execute(sa.text("SET lock_timeout = '100ms'"))
            conn.execute(sa.text(sql))
            return
        except sa.exc.DBAPIError as exc:
            if not _is_lock_timeout(exc):
                raise
            time.sleep(_RETRY_DELAY_SECONDS)
        finally:
            conn.execute(sa.text("RESET lock_timeout"))


def upgrade() -> None:
    with op.get_context().autocommit_block():
        conn = op.get_bind()
        _execute_with_lock_timeout(
            conn,
            "ALTER TABLE orders ADD CONSTRAINT ck_orders_note_not_null "
            "CHECK (note IS NOT NULL) NOT VALID",
        )
        conn.execute(
            sa.text(
                "ALTER TABLE orders VALIDATE CONSTRAINT ck_orders_note_not_null"
            )
        )
        _execute_with_lock_timeout(
            conn,
            "ALTER TABLE orders ALTER COLUMN note SET NOT NULL",
        )
        _execute_with_lock_timeout(
            conn,
            "ALTER TABLE orders DROP CONSTRAINT ck_orders_note_not_null",
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        conn = op.get_bind()
        _execute_with_lock_timeout(
            conn,
            "ALTER TABLE orders ALTER COLUMN note DROP NOT NULL",
        )
