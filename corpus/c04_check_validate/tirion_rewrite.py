"""CHECK amount_cents >= 0, op.create_check_constraint

Revision ID: c04
"""
import time

import sqlalchemy as sa  # noqa: F401
from alembic import op

revision = "c04"
down_revision = None
branch_labels = None
depends_on = None

_TABLE = "orders"
_CONSTRAINT = "ck_orders_amount_nonneg"

_LONG_TRANSACTION_LOCK_SQL = sa.text(
    """
    SELECT 1
    FROM pg_locks AS l
    JOIN pg_stat_activity AS a ON a.pid = l.pid
    WHERE l.locktype = 'relation'
      AND l.relation = to_regclass(:table_name)
      AND l.database = (
          SELECT oid FROM pg_database WHERE datname = current_database()
      )
      AND a.pid <> pg_backend_pid()
      AND (
          a.state LIKE 'idle in transaction%'
          OR (
              a.state = 'active'
              AND a.query_start < clock_timestamp() - interval '200 milliseconds'
          )
      )
    LIMIT 1
    """
)


def _wait_for_no_long_transactions(table_name: str) -> None:
    conn = op.get_bind()
    while conn.execute(
        _LONG_TRANSACTION_LOCK_SQL, {"table_name": table_name}
    ).scalar() is not None:
        time.sleep(0.1)


def _is_lock_timeout(exc: sa.exc.DBAPIError) -> bool:
    sqlstate = getattr(exc.orig, "pgcode", None) or getattr(
        exc.orig, "sqlstate", None
    )
    return sqlstate == "55P03" or "lock timeout" in str(exc).lower()


def _run_with_lock_timeout_retry(table_name: str, statement: str) -> None:
    conn = op.get_bind()
    while True:
        _wait_for_no_long_transactions(table_name)
        try:
            with op.get_context().autocommit_block():
                conn.execute(sa.text("SET lock_timeout = '100ms'"))
                try:
                    conn.execute(sa.text(statement))
                finally:
                    conn.execute(sa.text("RESET lock_timeout"))
        except sa.exc.DBAPIError as exc:
            if not _is_lock_timeout(exc):
                raise
            time.sleep(0.1)
            continue
        return


def upgrade() -> None:
    _run_with_lock_timeout_retry(
        _TABLE,
        f'ALTER TABLE "{_TABLE}" ADD CONSTRAINT "{_CONSTRAINT}" '
        f"CHECK (amount_cents >= 0) NOT VALID",
    )
    op.execute(
        sa.text(
            f'ALTER TABLE "{_TABLE}" VALIDATE CONSTRAINT "{_CONSTRAINT}"'
        )
    )


def downgrade() -> None:
    _run_with_lock_timeout_retry(
        _TABLE,
        f'ALTER TABLE "{_TABLE}" DROP CONSTRAINT "{_CONSTRAINT}"',
    )
