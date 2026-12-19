"""customers.email NOT NULL, raw SQL

Revision ID: c06
"""
import time

import sqlalchemy as sa  # noqa: F401
from alembic import op

revision = "c06"
down_revision = None
branch_labels = None
depends_on = None

_LONG_TRANSACTION_SQL = """
SELECT 1
FROM pg_locks l
JOIN pg_stat_activity a ON a.pid = l.pid
WHERE l.locktype = 'relation'
  AND l.database = (SELECT oid FROM pg_database WHERE datname = current_database())
  AND l.relation = to_regclass('customers')
  AND l.pid <> pg_backend_pid()
  AND (
      a.state IN ('idle in transaction', 'idle in transaction (aborted)')
      OR (
          a.state = 'active'
          AND a.query_start < clock_timestamp() - interval '200 milliseconds'
      )
  )
LIMIT 1
"""


def _wait_for_no_long_transactions(bind) -> None:
    query = sa.text(_LONG_TRANSACTION_SQL)
    while bind.execute(query).scalar() is not None:
        time.sleep(0.05)


def _is_lock_timeout(exc: BaseException) -> bool:
    orig = getattr(exc, "orig", exc)
    code = getattr(orig, "pgcode", None) or getattr(orig, "sqlstate", None)
    if code == "55P03":
        return True
    message = str(exc).lower()
    return "lock timeout" in message


def _execute_locking_ddl(bind, sql: str) -> None:
    """Run DDL needing a strong lock while avoiding blocking traffic.

    This must run in an autocommit block so the strong lock is released as soon
    as the statement completes and a lock timeout leaves the connection usable.
    """
    statement = sa.text(sql)
    set_timeout = sa.text("SET lock_timeout = '100ms'")
    reset_timeout = sa.text("RESET lock_timeout")

    while True:
        _wait_for_no_long_transactions(bind)
        bind.execute(set_timeout)
        try:
            bind.execute(statement)
            return
        except Exception as exc:
            if not _is_lock_timeout(exc):
                raise
        finally:
            bind.execute(reset_timeout)
        time.sleep(0.05)


def upgrade() -> None:
    constraint = "c06_customers_email_not_null"
    with op.get_context().autocommit_block():
        bind = op.get_bind()
        _execute_locking_ddl(
            bind,
            "ALTER TABLE customers ADD CONSTRAINT "
            f"{constraint} CHECK (email IS NOT NULL) NOT VALID",
        )
        bind.execute(
            sa.text(f"ALTER TABLE customers VALIDATE CONSTRAINT {constraint}")
        )
        _execute_locking_ddl(
            bind,
            "ALTER TABLE customers ALTER COLUMN email SET NOT NULL",
        )
        _execute_locking_ddl(
            bind,
            f"ALTER TABLE customers DROP CONSTRAINT {constraint}",
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        bind = op.get_bind()
        _execute_locking_ddl(
            bind,
            "ALTER TABLE customers ALTER COLUMN email DROP NOT NULL",
        )
