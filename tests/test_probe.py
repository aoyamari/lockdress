from lockdress_py.probe import count_invalid, invalid_index_sql


class FakeCursor:
    def __init__(self):
        self.sql = None

    def execute(self, sql):
        self.sql = sql

    def fetchall(self):
        return [("ix_a",), ("ix_b",)]


def test_sql_mentions_table():
    assert "'orders'::regclass" in invalid_index_sql("orders")


def test_count_invalid():
    cur = FakeCursor()
    assert count_invalid(cur, "orders") == 2
    assert "indisvalid" in cur.sql
