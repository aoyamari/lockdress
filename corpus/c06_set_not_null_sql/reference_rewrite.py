"""customers.email NOT NULL via validated CHECK (hand-written reference, not Tirion output)

Revision ID: c06
"""
import time

import sqlalchemy as sa  # noqa: F401
from alembic import op

LONG_HOLDER_SQL = """
SELECT count(*) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid
WHERE l.relation = ANY(%(rels)s::regclass[]) AND l.granted AND a.pid <> pg_backend_pid()
  AND (a.state LIKE 'idle in transaction%%' OR now() - coalesce(a.query_start, now()) > interval '200 ms')
"""


def _ddl(statement: str, tables: list[str], attempts: int = 60) -> None:
    """Run one strong-lock DDL without starting a lock queue: wait (lock-free) until no long transaction holds the
    tables, then try with a short lock_timeout; on timeout back off and retry. Never used for CONCURRENTLY builds."""
    bind = op.get_bind()
    for i in range(attempts):
        while bind.exec_driver_sql(LONG_HOLDER_SQL, {"rels": tables}).scalar():
            time.sleep(0.1)
        bind.exec_driver_sql("SET lock_timeout = '100ms'")
        try:
            bind.exec_driver_sql(statement)
            break
        except sa.exc.OperationalError as e:
            if "lock timeout" not in str(e) or i == attempts - 1:
                raise
            time.sleep(0.2)
    bind.exec_driver_sql("RESET lock_timeout")


revision = "c06"
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    # SET NOT NULL scans the table under ACCESS EXCLUSIVE. A validated CHECK (email IS NOT NULL) lets Postgres 12+
    # skip that scan; VALIDATE only takes SHARE UPDATE EXCLUSIVE. The brief ACCESS EXCLUSIVE steps go through _ddl.
    with op.get_context().autocommit_block():
        _ddl("ALTER TABLE customers ADD CONSTRAINT ck_customers_email_not_null CHECK (email IS NOT NULL) NOT VALID", ["customers"])
        op.execute("ALTER TABLE customers VALIDATE CONSTRAINT ck_customers_email_not_null")
        _ddl("ALTER TABLE customers ALTER COLUMN email SET NOT NULL", ["customers"])
        _ddl("ALTER TABLE customers DROP CONSTRAINT ck_customers_email_not_null", ["customers"])


def downgrade() -> None:
    op.execute("ALTER TABLE customers ALTER COLUMN email DROP NOT NULL")
