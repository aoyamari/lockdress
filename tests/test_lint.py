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


from lockdress_py.lint import classify  # noqa: E402


def _rules(src):
    return [f.rule for f in lint_source(src)]


HEAD = "from alembic import op\nimport sqlalchemy as sa\n\n"


def test_constraint_rules():
    assert _rules(HEAD + "def upgrade():\n    op.create_foreign_key('fk', 'o', 'c', ['a'], ['id'])\n") == ["LD003"]
    assert _rules(HEAD + "def upgrade():\n    op.create_check_constraint('ck', 'o', 'a > 0', postgresql_not_valid=True)\n") == []
    assert _rules(HEAD + "def upgrade():\n    op.execute('ALTER TABLE o ADD CONSTRAINT ck CHECK (a > 0)')\n") == ["LD003"]
    assert _rules(HEAD + "def upgrade():\n    op.execute('ALTER TABLE o ADD CONSTRAINT ck CHECK (a > 0) NOT VALID')\n") == []


def test_not_null_rules():
    assert _rules(HEAD + "def upgrade():\n    op.alter_column('o', 'n', nullable=False)\n") == ["LD004"]
    assert _rules(HEAD + "def upgrade():\n    op.execute('ALTER TABLE o ALTER COLUMN n SET NOT NULL')\n") == ["LD004"]
    safe = HEAD + ("def upgrade():\n    op.execute('ALTER TABLE o ADD CONSTRAINT ck CHECK (n IS NOT NULL) NOT VALID')\n"
                   "    op.execute('ALTER TABLE o VALIDATE CONSTRAINT ck')\n"
                   "    op.execute('ALTER TABLE o ALTER COLUMN n SET NOT NULL')\n")
    assert _rules(safe) == []


def test_needs_human_rules_and_classify():
    t = HEAD + "def upgrade():\n    op.alter_column('o', 'a', type_=sa.BigInteger())\n"
    assert _rules(t) == ["LD005"] and classify(lint_source(t)) == "needs-human"
    assert _rules(HEAD + "def upgrade():\n    op.execute('ALTER TABLE o ALTER COLUMN a TYPE bigint')\n") == ["LD005"]
    v = HEAD + "def upgrade():\n    op.add_column('o', sa.Column('u', sa.Uuid(), server_default=sa.text('gen_random_uuid()')))\n"
    assert _rules(v) == ["LD006"]
    assert _rules(HEAD + "def upgrade():\n    op.execute('ALTER TABLE o ADD COLUMN r float DEFAULT random()')\n") == ["LD006"]
    assert _rules(HEAD + "def upgrade():\n    op.execute('UPDATE o SET s = lower(s)')\n") == ["LD007"]
    assert classify([]) == "safe"
    assert classify(lint_source(BLOCKING)) == "rewrite"


def test_downgrade_is_ignored():
    src = HEAD + "def upgrade():\n    pass\n\ndef downgrade():\n    op.create_index('i', 't', ['c'])\n"
    assert _rules(src) == []
