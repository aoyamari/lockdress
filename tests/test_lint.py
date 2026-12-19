from lockdress_py.lint import lint_source

BLOCKING = '''
from alembic import op

def upgrade():
    op.create_index("ix_orders_customer", "orders", ["customer_id"])
'''

SAFE = '''
from alembic import op

def upgrade():
    with op.get_context().autocommit_block():
        op.execute("CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_orders_customer ON orders (customer_id)")
'''

CIC_IN_TX = '''
from alembic import op

def upgrade():
    op.execute("CREATE INDEX CONCURRENTLY ix ON orders (customer_id)")
'''

RAW_PLAIN = '''
from alembic import op

def upgrade():
    op.execute("create unique index ix ON orders (id)")
'''

KW_CONCURRENT = '''
from alembic import op

def upgrade():
    with op.get_context().autocommit_block():
        op.create_index("ix", "orders", ["customer_id"], postgresql_concurrently=True)
    op.create_index("ix2", "orders", ["status"], postgresql_concurrently=True)
'''


def test_blocking_create_index_flagged():
    assert [f.rule for f in lint_source(BLOCKING)] == ["LD001"]


def test_safe_cic_clean():
    assert lint_source(SAFE) == []


def test_cic_inside_transaction_flagged():
    assert [f.rule for f in lint_source(CIC_IN_TX)] == ["LD002"]


def test_raw_plain_sql_flagged():
    assert [f.rule for f in lint_source(RAW_PLAIN)] == ["LD001"]


def test_concurrently_keyword():
    findings = lint_source(KW_CONCURRENT)
    assert [(f.line, f.rule) for f in findings] == [(7, "LD002")]
