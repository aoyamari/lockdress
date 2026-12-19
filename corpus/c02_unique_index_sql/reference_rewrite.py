"""unique index on customers(email), CONCURRENTLY (hand-written reference, not Tirion output)

Revision ID: c02
"""
import sqlalchemy as sa  # noqa: F401
from alembic import op

revision = "c02"
down_revision = None
branch_labels = None
depends_on = None

def _drop_invalid(name: str) -> None:
    """A crashed CONCURRENTLY build leaves an INVALID index that IF NOT EXISTS would silently keep."""
    bind = op.get_bind()
    invalid = bind.exec_driver_sql(
        "SELECT 1 FROM pg_index WHERE indexrelid = to_regclass(%(n)s) AND NOT indisvalid", {"n": name}
    ).first()
    if invalid:
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")


def upgrade() -> None:
    with op.get_context().autocommit_block():
        _drop_invalid("ux_customers_email")
        op.execute("CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS ux_customers_email ON customers (email)")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ux_customers_email")
