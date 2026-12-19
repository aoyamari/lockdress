"""FK orders.customer_id -> customers.id, NOT VALID then VALIDATE (hand-written reference, not Tirion output)

Revision ID: c03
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


revision = "c03"
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    with op.get_context().autocommit_block():
        _ddl("ALTER TABLE orders ADD CONSTRAINT fk_orders_customer FOREIGN KEY (customer_id) "
             "REFERENCES customers (id) NOT VALID", ["orders", "customers"])
        op.execute("ALTER TABLE orders VALIDATE CONSTRAINT fk_orders_customer")  # SHARE UPDATE EXCLUSIVE only


def downgrade() -> None:
    op.drop_constraint("fk_orders_customer", "orders", type_="foreignkey")
